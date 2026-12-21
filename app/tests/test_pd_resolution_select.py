"""⑤分辨率选择（2026-12-16 用户「这里不能选480」）：Seedance2.5 固定480P（2026-12-17 定版，720P 已移除）：
段价/总价联动、720P 明确拦截、提交参数透传、前端选择器接线。全部 tmp mock，不真实计费。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from tests.test_product_drama_segments import DOC
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"
BASE = "/api/projects/res_drama/product-drama"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss",
                                      "password": "boss-pass-1"}).status_code == 200
    r = c.post("/api/projects", json={"id": "res_drama", "title": "分辨率测试",
                                      "aspect": "9:16", "target_seconds": 600,
                                      "form": "商品短剧"})
    assert r.status_code == 201, r.text
    ep = root / "res_drama" / "剧集" / "EP001"
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "视频提示词.md").write_text(DOC, encoding="utf-8")
    # 设定图补齐，段可生成（预览总价计入）
    home = ep / "设定图"
    home.mkdir(exist_ok=True)
    for f in ("s1_街道.jpg", "01_小林.jpg", "_ref_product.png"):
        (home / f).write_bytes(b"\xff\xd8fake")
    r = c.put(f"{BASE}/settings", json={"target_model": "seedance-2.5"})
    assert r.status_code == 200, r.text
    return c, tmp_path


def test_480_price_and_persistence(env):
    c, _ = env
    d = c.get(f"{BASE}/segments").json()
    assert d["resolution"] == "480P"
    assert d["resolutions"] == ["480P"]
    assert d["price_per_second"] == {"480P": 0.17}
    assert d["segments"][0]["price"]["cost"] == 2.04
    assert d["preview_total_cost"] == round(2.04 * len(d["segments"]), 2)
    assert c.get(f"{BASE}/settings").json()["resolution"] == "480P"
    # 720P 已移除：设置/段卡/生成显式传参均拦截明示
    for r in (c.put(f"{BASE}/settings", json={"resolution": "720P"}),
              c.get(f"{BASE}/segments", params={"resolution": "720P"}),
              c.post(f"{BASE}/segments/1/generate",
                     json={"confirm": True, "resolution": "720P"}),
              c.post(f"{BASE}/segments/1/generate",
                     json={"confirm": True, "model": "wan3"})):
        assert r.status_code == 400 and "480P" in r.json()["detail"], r.text


def test_unsupported_resolution_rejected(env):
    c, _ = env
    r = c.put(f"{BASE}/settings", json={"resolution": "1080P"})
    assert r.status_code == 400 and "不支持分辨率" in r.json()["detail"]
    r = c.get(f"{BASE}/segments", params={"resolution": "1080P"})
    assert r.status_code == 400 and "不支持分辨率" in r.json()["detail"]


def test_old_model_and_720_fallback(env):
    c, tmp = env
    # 旧选择 wan3/720P 落盘后读取自动回退 Seedance 2.5 480P
    import json
    cfgp = tmp / "projects" / "res_drama" / "short-drama.json"
    cfg = json.loads(cfgp.read_text(encoding="utf-8"))
    cfg["product_drama"]["target_model"] = "wan3"
    cfg["product_drama"]["resolution"] = "720P"
    cfgp.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    st = c.get(f"{BASE}/settings").json()
    assert st["settings"]["target_model"] == "seedance-2.5"
    assert st["resolution"] == "480P" and list(st["models"]) == ["seedance-2.5"]
    d = c.get(f"{BASE}/segments").json()
    assert d["resolution"] == "480P" and d["resolutions"] == ["480P"]


def test_generate_passes_resolution(env, monkeypatch):
    c, _ = env
    from app import pd_video, product_drama as pd
    seen = {}

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 prompt_override=None, progress_cb=None):
        seen.update(model=model, resolution=resolution, index=index)
        return {"version": 1, "cost": 2.13, "path": "x.mp4"}

    monkeypatch.setattr(pd_video, "run_segment_api", fake_run)
    assert c.put(f"{BASE}/settings",
                 json={"resolution": "480P"}).status_code == 200
    # 不传 resolution：取项目已存 480P 提交（后台线程，轮询 job）
    r = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert r.status_code == 202, r.text
    assert r.json()["resolution"] == "480P"
    import time
    job = {}
    for _ in range(100):
        if seen:
            break
        job = c.get(f"/api/jobs/{r.json()['id']}").json()
        if job.get("status") == "error":
            break
        time.sleep(0.1)
    assert job.get("status") != "error", job.get("error")
    assert seen == {"model": "seedance-2.5", "resolution": "480P", "index": 1}


def test_frontend_resolution_selector_wiring():
    js = adapter_source()
    assert 'id="pdResolution"' in js and 'id="nodeSegResolution"' in js
    assert "pdResolutionOptions" in js
    assert "pdSaveSettings({ resolution:" in js
    assert "resolution: d.resolution" in js
    assert "resolution: segResVal()" in js
    assert "Muse ¥0 固定档位" in js
    # 创作页已有分辨率下拉（核查确认不缺）
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="cvResolution"' in html
