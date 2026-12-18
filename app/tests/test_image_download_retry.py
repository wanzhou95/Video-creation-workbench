"""生图下载失败：URL先落库+退避重试+重新下载零生成调用。

根因（2026-12-18）：Seedream 已生成扣费后单次下载 SSL EOF，
URL 没保存，点重试生成会重复扣费。mock requests，不真调用。
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
import requests
from app import media
from app.config import settings


class Resp:
    def __init__(self, data=None, content=b""):
        self._data, self.content = data, content
    def json(self):
        return self._data
    def raise_for_status(self):
        pass


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "_DOWNLOAD_BACKOFF", (0, 0, 0))
    monkeypatch.setattr(settings, "projects_root", tmp_path)
    monkeypatch.setattr(settings, "volcengine_image_configured", True)
    monkeypatch.setattr(settings, "ark_api_key", "test-key")
    posts = {"n": 0}
    def fake_post(url, json=None, headers=None, timeout=None):
        posts["n"] += 1
        return Resp({"data": [{"url": "https://example.com/x.jpeg?sig=secret"}]})
    monkeypatch.setattr(requests, "post", fake_post)
    return posts


def test_download_retries_then_succeeds(env, monkeypatch):
    gets = {"n": 0}
    def flaky_get(url, timeout=None):
        gets["n"] += 1
        if gets["n"] < 3:
            raise requests.exceptions.SSLError("EOF occurred")
        return Resp(content=b"jpeg-bytes")
    monkeypatch.setattr(requests, "get", flaky_get)
    job = media.run_image("一只猫", pid="demo", provider="volcengine",
                          anchor_label="01_苏总_换装后")
    assert job["status"] == "succeeded"
    assert gets["n"] == 3 and env["n"] == 1  # 只生成一次
    assert Path(job["output_path"]).read_bytes() == b"jpeg-bytes"
    assert job["result_url"].startswith("https://example.com/")


def test_download_failed_keeps_url_and_redownload_no_regen(env, monkeypatch):
    monkeypatch.setattr(requests, "get",
                        lambda url, timeout=None: (_ for _ in ()).throw(
                            requests.exceptions.SSLError(
                                "EOF https://example.com/x.jpeg?sig=secret")))
    with pytest.raises(media.MediaError) as ei:
        media.run_image("一只猫", pid="demo", provider="volcengine",
                        anchor_label="01_苏总_换装后")
    e = ei.value
    assert e.download_failed and e.submitted and e.job_id
    assert "sig=secret" not in str(e)  # 签名URL不进错误文案
    job = media.get_job(e.job_id)
    assert job["status"] == "download_failed"  # 区别于生成失败 failed
    assert job["result_url"].startswith("https://example.com/")
    assert "sig=secret" not in (job["error"] or "")
    assert media.latest_download_failed("demo")["01_苏总_换装后"]["id"] == e.job_id

    # 重新下载：只 GET，不再 POST 生成（不重复扣费）
    monkeypatch.setattr(requests, "get",
                        lambda url, timeout=None: Resp(content=b"jpeg-bytes"))
    job2 = media.redownload_image_job(e.job_id)
    assert env["n"] == 1
    assert job2["status"] == "succeeded"
    assert Path(job2["output_path"]).read_bytes() == b"jpeg-bytes"
    assert media.latest_download_failed("demo") == {}


def test_redownload_without_url_errors(env, monkeypatch):
    media._record_job(id="abc123", pid="demo", ep="EP001", shot="x",
                      provider="volcengine-image", status="failed",
                      output_path="/tmp/x.jpeg", created_at=1)
    with pytest.raises(media.MediaError, match="没有保存图片URL"):
        media.redownload_image_job("abc123")


def test_legacy_failed_with_url_in_error_is_redownloadable(env, monkeypatch, tmp_path):
    media._record_job(
        id="legacy1", pid="demo", ep="EP001", shot="01_苏总_换装后",
        node_id="01_苏总_换装后", provider="volcengine-image",
        status="failed", output_path=str(tmp_path / "legacy.jpeg"), created_at=2,
        error="下载失败: HTTPSConnectionPool Max retries exceeded "
              "with url: https://example.com/old.jpeg?sig=x (SSLError)")
    assert media.latest_download_failed("demo")["01_苏总_换装后"]["id"] == "legacy1"
    monkeypatch.setattr(requests, "get",
                        lambda url, timeout=None: Resp(content=b"old-bytes"))
    job = media.redownload_image_job("legacy1")
    assert env["n"] == 0  # 零生成调用
    assert job["status"] == "succeeded"
