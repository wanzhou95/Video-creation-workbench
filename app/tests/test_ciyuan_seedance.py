"""Seedance 2.5 来源切 Ciyuan（RXMF-seedance2.5-flash，FY 已下线）：注册表/价格/payload/
提交轮询下载/失败退款路径/未配 key 报错（全 mock，无真实请求无计费）。"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import create_video as cv
from app import pd_video  # 拆分7a patch目标直引
from app import pd_video
from app.config import settings
from app.tests._adapter_src import adapter_source


def test_registry_and_price():
    spec = pd_video.VIDEO_MODELS["seedance-2.5"]
    assert spec["provider"] == "ciyuan"
    assert spec["model_id"] == "RXMF-seedance2.5-flash"
    assert spec["label"] == "Seedance 2.5（Ciyuan）"
    assert spec["ref_image_max"] == 10
    assert spec["resolutions"] == ["480P", "720P"]
    # 11.8s 向上取整 12s × 0.31 = 3.72 积分≈元
    p = pd_video.segment_price("seedance-2.5", 11.8, "720P")
    assert p["cost"] == 3.72 and p["unit_price_per_second"] == 0.31
    assert p["estimated"] is False and "积分" in p["price_note"]
    assert pd_video.segment_price("seedance-2.5", 4, "480P")["cost"] == 0.68
    with pytest.raises(ValueError):  # Ciyuan 无 1080P
        pd_video.segment_price("seedance-2.5", 4, "1080P")
    # Seedance 2.0 保持方舟不变
    assert pd_video.VIDEO_MODELS["seedance"]["provider"] == "ark"


def test_ciyuan_platform_seconds_ceil_billed_exact():
    # 用户口径：13.5→14 生成/计费（14×0.17=¥2.38）；整数不变
    p = pd_video.segment_price("seedance-2.5", 13.5, "480P")
    assert p["platform_seconds"] == 14 and p["billed_seconds"] == 14
    assert p["cost"] == 2.38 and "原13.5s→按14s生成/计费" in p["duration_note"]
    p2 = pd_video.segment_price("seedance-2.5", 14.5, "480P")
    assert p2["platform_seconds"] == 15 and p2["cost"] == 2.55
    p3 = pd_video.segment_price("seedance-2.5", 10, "480P")
    assert p3["platform_seconds"] == 10 and p3["duration_note"] == ""
    js = adapter_source()
    assert "segDurationText" in js and "平台生成约" in js
    assert "duration_note" in js and "成片实际" in js


def test_ciyuan_payload(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ciyuanart_seedance_model", "RXMF-seedance2.5-flash")
    img = tmp_path / "a.jpg"; img.write_bytes(b"\xff\xd8fake")
    first = tmp_path / "f.jpg"; first.write_bytes(b"\xff\xd8fake")
    body = pd_video.ciyuan_payload("提示词", [img], duration=11.8, ratio="9:16",
                             resolution="720P", negative="No text",
                             first_frame=first)
    assert body["model"] == "RXMF-seedance2.5-flash"
    assert body["seconds"] == 12 and body["aspect_ratio"] == "9:16"  # 11.8 向上取整提交
    assert body["resolution"] == "720p"
    assert body["images"][0].startswith("data:image/jpeg;base64,")
    assert body["first_frame"].startswith("data:image/jpeg;base64,")
    assert "last_frame" not in body and "负向清单" in body["prompt"]
    with pytest.raises(ValueError):  # 无 21:9
        pd_video.ciyuan_payload("x", [], duration=5, ratio="21:9", resolution="720P")
    monkeypatch.setattr(settings, "ciyuanart_seedance_model", "FY-seedance2.5-flash")
    with pytest.raises(ValueError, match="已下线"):  # FY 下线拦截不扣费
        pd_video.ciyuan_payload("x", [], duration=5, ratio="16:9", resolution="480P")
    monkeypatch.setattr(settings, "ciyuanart_seedance_model", "RXMF-seedance2.5-flash")
    with pytest.raises(ValueError):  # 参考图上限 10
        pd_video.ciyuan_payload("x", [img] * 11, duration=5, ratio="16:9",
                          resolution="720P")


class _Resp:
    def __init__(self, data=None, content=b"", status_code=200, headers=None):
        self._data, self.content = data or {}, content
        self.status_code = status_code
        self.headers = headers or {}
        self.text = json.dumps(self._data, ensure_ascii=False)
    def json(self):
        return self._data
    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _MockCiyuan:
    """提交→processing→completed→下载；记录请求形状与鉴权头（不打印 key）。"""
    def __init__(self, final="completed"):
        self.posts, self.gets, self.polls = [], [], 0
        self.final = final
    def post(self, url, headers=None, json=None):
        self.posts.append((url, headers or {}, json or {}))
        return _Resp({"id": "task_mock1", "status": "queued",
                      "model": "RXMF-seedance2.5-flash", "seconds": 11.8},
                     headers={"X-Vozeb-Pro-Points-Cost": "3.66",
                              "X-Vozeb-Pro-Points-Remaining": "196.34"})
    def get(self, url, headers=None):
        self.gets.append(url)
        if url.endswith("/videos/task_mock1"):
            self.polls += 1
            if self.polls == 1:
                return _Resp({"id": "task_mock1", "status": "processing"})
            if self.final == "failed":
                return _Resp({"id": "task_mock1", "status": "failed",
                              "error": "asset_not_accepted"},
                             headers={"X-Vozeb-Pro-Points-Refunded": "3.66"})
            return _Resp({"id": "task_mock1", "status": "completed",
                          "result_url": "https://cdn.example/v.mp4"})
        return _Resp(content=b"fake-mp4")


def test_run_ciyuan_video_mock(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ciyuanart_api_key", "test-key-not-real")
    monkeypatch.setattr(settings, "ciyuanart_base_url", "https://ciyuanart.im/v1")
    monkeypatch.setattr(pd_video.time, "sleep", lambda s: None)  # 拆分7a直引
    client = _MockCiyuan()
    out = tmp_path / "out.mp4"
    res = pd_video.run_ciyuan_video(client, {"model": "RXMF-seedance2.5-flash",
                                       "prompt": "x", "seconds": 11.8,
                                       "aspect_ratio": "9:16",
                                       "resolution": "720p"}, out)
    assert out.read_bytes() == b"fake-mp4"
    assert res["task_id"] == "task_mock1" and res["cost_points"] == "3.66"
    url, headers, body = client.posts[0]
    assert url == "https://ciyuanart.im/v1/videos"
    assert headers["Authorization"].startswith("Bearer ")
    assert headers["Content-Type"] == "application/json"
    assert headers["Idempotency-Key"]


def test_run_ciyuan_video_failed_polls_to_refund(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ciyuanart_api_key", "test-key-not-real")
    monkeypatch.setattr(pd_video.time, "sleep", lambda s: None)  # 拆分7a直引
    client = _MockCiyuan(final="failed")
    with pytest.raises(ValueError, match="失败"):
        pd_video.run_ciyuan_video(client, {"model": "RXMF-seedance2.5-flash",
                                     "prompt": "x", "seconds": 4,
                                     "aspect_ratio": "16:9",
                                     "resolution": "480p"}, tmp_path / "o.mp4")
    assert client.polls == 2  # 轮询到 failed 才抛（触发平台退款）


def test_run_ciyuan_video_no_key(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ciyuanart_api_key", "")
    with pytest.raises(ValueError, match="CIYUANART_API_KEY"):
        pd_video.run_ciyuan_video(_MockCiyuan(), {"model": "m"}, tmp_path / "o.mp4")


def test_create_video_ciyuan_ready_and_validate(monkeypatch):
    monkeypatch.setattr(settings, "ciyuanart_api_key", "")
    p = cv.preview(prompt="猫", model="seedance-2.5", mode="reference_image",
                   duration=10, aspect="9:16", resolution="720P", image_count=3)
    assert p["label"] == "Seedance 2.5（Ciyuan）"
    assert p["estimated_cost"] == 3.1 and not p["ready"]
    assert "CIYUANART_API_KEY" in p["hint"]
    monkeypatch.setattr(settings, "ciyuanart_api_key", "test-key-not-real")
    p = cv.preview(prompt="猫", model="seedance-2.5", mode="text_to_video",
                   duration=10, aspect="9:16", resolution="720P", image_count=0)
    assert p["ready"]
    with pytest.raises(ValueError):  # Ciyuan 无 21:9
        cv.validate(prompt="x", model="seedance-2.5", mode="text_to_video",
                    duration=10, aspect="21:9", resolution="720P", image_count=0)
    with pytest.raises(ValueError):  # Ciyuan 无 1080P
        cv.validate(prompt="x", model="seedance-2.5", mode="text_to_video",
                    duration=10, aspect="16:9", resolution="1080P", image_count=0)
    with pytest.raises(ValueError):  # 参考图上限 10
        cv.validate(prompt="x", model="seedance-2.5", mode="reference_image",
                    duration=10, aspect="16:9", resolution="720P", image_count=11)


def test_frontend_labels_ciyuan():
    web = Path(__file__).resolve().parent.parent / "web"
    for name in ("adapter-core.js", "adapter-confirm.js", "adapter-account.js",
                 "adapter-init.js", "canvas3.js", "index.html"):
        text = (web / name).read_text(encoding="utf-8")
        assert "Seedance 2.5（火山方舟）" not in text, name
    assert "Seedance 2.5（Ciyuan）" in adapter_source()
    assert "Seedance 2.5（Ciyuan）" in (web / "index.html").read_text(encoding="utf-8")
