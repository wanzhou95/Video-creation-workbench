"""顶部统一模型选择器：drama10 只留 Muse/Seedance2.5 480P、持久化、
③target_model/⑤通道同步、剧本生成模型标注。tmp，不计费。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"; root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"}).status_code == 200
    r = c.post("/api/projects", json={"id": "pd_t", "title": "商品测试",
                                     "aspect": "9:16", "target_seconds": 600,
                                     "form": "商品短剧"})
    assert r.status_code == 201, r.text
    return c


def test_top_selector_models_persist_and_sync(client):
    meta = client.get("/api/projects/pd_t").json()
    assert meta["product_drama"]["flow"] == "drama10"
    assert meta["llm_model"]
    # 商品短剧只留 Muse 与 Seedance 2.5 480P，旧模型切换被拒明示
    for model in ("seedance", "happywan", "h3", "wan3"):
        r = client.put("/api/projects/pd_t/nodes/suite", json={"model": model})
        assert r.status_code == 400 and "只支持 Muse" in r.json()["detail"]
    r = client.put("/api/projects/pd_t/nodes/suite", json={"model": "seedance-2.5"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["model"] == "seedance-2.5" and body["suite"] == "api"
    assert body["target_model"] == "seedance-2.5"
    meta2 = client.get("/api/projects/pd_t").json()
    assert meta2["studio_model"] == "seedance-2.5"
    assert meta2["product_drama"]["target_model"] == "seedance-2.5"
    assert meta2["product_drama"]["resolution"] == "480P"
    st = client.get("/api/projects/pd_t/product-drama/settings").json()
    assert list(st["models"]) == ["seedance-2.5"] and st["resolution"] == "480P"
    # Muse：全流程半自动，③规格同步 Seedance 2.5 480P
    r = client.put("/api/projects/pd_t/nodes/suite", json={"model": "muse"})
    assert r.json()["suite"] == "muse" and r.json()["target_model"] == "seedance-2.5"
    assert client.get("/api/projects/pd_t").json()["studio_model"] == "muse"
    # ③改旧模型/720P 被拒；存其它设置不踢出 Muse
    assert client.put("/api/projects/pd_t/product-drama/settings",
                      json={"target_model": "wan3"}).status_code == 400
    assert client.put("/api/projects/pd_t/product-drama/settings",
                      json={"resolution": "720P"}).status_code == 400
    client.put("/api/projects/pd_t/product-drama/settings",
               json={"inspiration": "灵感"})
    assert client.get("/api/projects/pd_t").json()["studio_model"] == "muse"
    assert client.put("/api/projects/pd_t/nodes/suite",
                      json={"model": "bogus"}).status_code == 400


def test_seedance_segment_price_estimated_and_h3_spec():
    from app import pd_segments, pd_video
    p = pd_video.segment_price("seedance", 11.8, "720P")
    assert p["estimated"] is True and p["cost"] > 0
    assert pd_video.model_spec("h3")["ref_image_max"] == 1
    block = pd_segments.segment_format_block("h3", 600)
    assert "只支持首帧" in block and "图 2" not in block.split("硬规则")[0]
    block_s = pd_segments.segment_format_block("seedance", 600)
    assert "图片 1" in block_s or "图片1" in block_s


def test_frontend_selector_and_text_model_note():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = adapter_source()
    assert "studioModelSelect" in html and "studioModelOptions" in html
    assert "['muse','seedance-2.5']" in html
    assert "Seedance 2.5 · 480P ¥0.17/s" in html
    assert "['muse','h3','wan3']" in html  # 其它工作室不变
    assert "剧本生成：Muse 任务 ¥0" in html
    assert "pdTextModelNote" in html
    assert "META.llm_model" in js and "studio_model" in js
    assert "JSON.stringify({ model: k })" in js
