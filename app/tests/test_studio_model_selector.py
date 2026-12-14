"""顶部统一模型选择器：drama10 全模型可选（含 Seedance/H3）、持久化、
③target_model/⑤通道同步、剧本生成模型标注。tmp，不计费。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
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
    assert meta["llm_model"]  # 剧本生成模型下发前端标注（非密钥）
    for model in ("seedance", "seedance-2.5", "happywan", "h3", "wan3"):
        r = client.put("/api/projects/pd_t/nodes/suite", json={"model": model})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["model"] == model and body["suite"] == "api"
        assert body["target_model"] == model and body["llm_model"] == meta["llm_model"]
        meta2 = client.get("/api/projects/pd_t").json()
        assert meta2["studio_model"] == model
        assert meta2["product_drama"]["target_model"] == model
        st = client.get("/api/projects/pd_t/product-drama/settings").json()
        assert st["studio_model"] == model and st["settings"]["target_model"] == model
        assert model in st["models"]  # ①③下拉同源注册表
    # Muse：全流程半自动，target_model 保留作段提示词规格
    r = client.put("/api/projects/pd_t/nodes/suite", json={"model": "muse"})
    assert r.json()["suite"] == "muse" and r.json()["target_model"] == "wan3"
    assert client.get("/api/projects/pd_t").json()["studio_model"] == "muse"
    # ①③改 target_model 反向同步顶部（api 套）；未改模型存设置不踢出 Muse
    client.put("/api/projects/pd_t/product-drama/settings",
               json={"target_model": "wan3", "inspiration": "灵感"})
    assert client.get("/api/projects/pd_t").json()["studio_model"] == "muse"
    client.put("/api/projects/pd_t/product-drama/settings",
               json={"target_model": "seedance"})
    meta3 = client.get("/api/projects/pd_t").json()
    assert meta3["studio_model"] == "seedance" and meta3["generation_suite"] == "api"
    assert client.put("/api/projects/pd_t/nodes/suite",
                      json={"model": "bogus"}).status_code == 400


def test_seedance_segment_price_estimated_and_h3_spec():
    from app import product_drama as pd
    p = pd.segment_price("seedance", 11.8, "720P")
    assert p["estimated"] is True and p["cost"] > 0
    assert pd.model_spec("h3")["ref_image_max"] == 1
    block = pd.segment_format_block("h3", 600)
    assert "只支持首帧" in block and "图 2" not in block.split("硬规则")[0]
    block_s = pd.segment_format_block("seedance", 600)
    assert "图片 1" in block_s or "图片1" in block_s


def test_frontend_selector_and_text_model_note():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = (WEB / "adapter.js").read_text(encoding="utf-8")
    assert "studioModelSelect" in html and "studioModelOptions" in html
    for k in ("'happywan'", "'seedance'", "'seedance-2.5'", "'h3'"):
        assert k in html, k
    assert "剧本生成：Muse 任务 ¥0" in html
    assert "pdTextModelNote" in html
    assert "META.llm_model" in js and "studio_model" in js
    assert "JSON.stringify({ model: k })" in js
