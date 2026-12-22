"""火山方舟 Seedream-5.0-flash 生图通道：能力矩阵/价格/preview/请求组装。

mock requests，不真调用、不计费；key 只从 .env 的 ARK_API_KEY 读，测试用假 key。
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.config import settings
from app.project import Project
import json


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "generation_suite": "api",
         "format": {"aspect_ratio": "9:16"}}), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(settings, "projects_root", tmp_path)
    return Project(root)


def test_capability_and_price_registered():
    cap = media.IMAGE_PROVIDERS["volcengine"]
    assert cap["models"] == ["doubao-seedream-5-0-flash-260915"]
    assert cap["reference_image"] is True
    assert media.IMAGE_PRICE["doubao-seedream-5-0-flash-260915"] == 0.12
    assert media.capabilities()["image"]["volcengine"] is cap


def test_preview_estimates_seedream_price(proj):
    out = nodes._preview(proj, ep="EP001", suite="api", kind="image",
                         mode="image_to_image", prompt="x", node_id="n",
                         params={"provider": "volcengine"},
                         references=[{"path": "a.png"}])
    assert out["provider"] == "volcengine"
    assert out["model"] == "doubao-seedream-5-0-flash-260915"
    assert out["estimated_cost"] == 0.12


def test_missing_key_blocks_before_billing(proj, monkeypatch):
    monkeypatch.setattr(settings, "volcengine_image_configured", False)
    # 真 key 必须一并清空：只关 configured 标志曾真发 Ark（欠费未扣费）；
    # conftest 网络哨兵兜底，触网即 AssertionError 而非计费请求
    monkeypatch.setattr(settings, "ark_api_key", "")
    with pytest.raises(media.MediaError, match="ARK_API_KEY"):
        media.run_image("一只猫", pid="demo", provider="volcengine")


def test_request_payload_and_download(proj, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "volcengine_image_configured", True)
    monkeypatch.setattr(settings, "ark_api_key", "test-key")
    ref = tmp_path / "demo" / "ref.png"
    ref.write_bytes(b"\x89PNG")
    seen = {}

    class Resp:
        def __init__(self, data=None, content=b""):
            self._data, self.content = data, content
        def json(self):
            return self._data
        def raise_for_status(self):
            pass

    import requests
    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, payload=json, headers=headers)
        return Resp({"data": [{"url": "https://example.com/x.jpeg"}]})
    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(requests, "get", lambda url, timeout=None: Resp(content=b"jpeg-bytes"))

    job = media.run_image("一只猫", pid="demo", aspect_ratio="9:16",
                          provider="volcengine", reference_image=str(ref),
                          anchor_label="IMG-TEST-01")
    assert seen["url"].endswith("/images/generations")
    assert seen["headers"]["Authorization"] == "Bearer test-key"
    p = seen["payload"]
    assert p["model"] == "doubao-seedream-5-0-flash-260915"
    assert p["size"] == "1584x2816" and p["watermark"] is False
    assert p["image"].startswith("data:image/png;base64,")
    assert job["status"] == "succeeded" and job["provider"] == "volcengine-image"
    assert job["cost"] == 0.12
    assert Path(job["output_path"]).read_bytes() == b"jpeg-bytes"
