"""商品短剧画风选择：默认超写实真人剧/切换持久化/注入③④⑤/切换后过期。

tmp 项目，mock 不计费，不碰真实数据。
"""
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source

SEG_DOC = """# 测试片 段提示词

## 通用负向词（每段都带）

```
No subtitles, no watermark
```

## 段 1｜场 1｜街道 · 开场

**上传素材**：图 1 = `s1_街道.jpg`（场景首帧）

```
街道清晨，11.8 秒。场景参考图1。
分镜1（0-11.8s）：全景，人物走进画面。
```
"""


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    d = root / "pd_proj" / "剧集" / "EP001"
    d.mkdir(parents=True)
    (root / "pd_proj" / "short-drama.json").write_text(json.dumps(
        {"title": "pd", "owner": "boss", "generation_suite": "muse",
         "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
         "format": {"aspect_ratio": "9:16"},
         "product_drama": {"flow": "drama10", "target_seconds": 600,
                           "target_model": "wan3"}}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setattr(settings, "projects_root", root)
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss",
                                      "password": "boss-pass-1"}).status_code == 200
    return c, root


def _proj(root):
    from app.project import Project
    return Project(root / "pd_proj")


def test_default_style_for_existing_drama10_no_rewrite(env):
    c, root = env
    before = (root / "pd_proj/short-drama.json").read_text(encoding="utf-8")
    d = c.get("/api/projects/pd_proj/style").json()
    assert d["current"]["style_id"] == "photoreal_drama"
    assert d["current"]["name"] == "超写实真人剧"
    assert d["current"]["source"] == "default"
    assert d["default_style_id"] == "photoreal_drama"
    names = [s["name"] for s in d["presets"]]
    assert names[0] == "超写实真人剧" and "国漫3D半写实仿真人" in names
    # 存量项目默认显示不改写文档
    assert (root / "pd_proj/short-drama.json").read_text(encoding="utf-8") == before
    meta = c.get("/api/projects/pd_proj").json()
    assert meta["style"]["current"]["name"] == "超写实真人剧"
    assert meta["pd_step_stale"] == {"4": False, "5": False}


def test_new_product_project_defaults_style(env):
    c, root = env
    r = c.post("/api/projects", json={"id": "pd_new", "title": "新短剧",
                                      "form": "商品短剧", "aspect": "9:16",
                                      "target_seconds": 600})
    assert r.status_code == 201, r.text
    cfg = json.loads((root / "pd_new/short-drama.json").read_text(encoding="utf-8"))
    assert cfg["style_id"] == "photoreal_drama"
    assert cfg["style_name"] == "超写实真人剧"
    assert not cfg.get("style_changed_at")  # 新建默认不误标过期


def test_switch_persists_and_marks_345_stale(env):
    c, root = env
    from app import nodes as node_layer, pd_auto
    ep = root / "pd_proj/剧集/EP001"
    (ep / "原剧本.md").write_text("# 原剧本\n内容", encoding="utf-8")
    (ep / "剧本.md").write_text("# 剧本\n内容", encoding="utf-8")
    (ep / "视频提示词.md").write_text(SEG_DOC, encoding="utf-8")
    home = ep / "设定图"; home.mkdir()
    (home / "s1_街道.jpg").write_bytes(b"jpg")
    film = ep / "制作成果/成片"; film.mkdir(parents=True)
    (film / "pd_proj_EP001_成片.mp4").write_bytes(b"mp4")
    old = time.time() - 100
    for f in (ep / "原剧本.md", ep / "剧本.md", ep / "视频提示词.md",
              home / "s1_街道.jpg",
              film / "pd_proj_EP001_成片.mp4"):
        os.utime(f, (old, old))
    p = _proj(root)
    assert node_layer.stage_stale_map(p)["segment-prompts"]["stale"] is False
    r = c.put("/api/projects/pd_proj/style", json={"style_id": "guoman3d"})
    assert r.status_code == 200
    cfg = json.loads((root / "pd_proj/short-drama.json").read_text(encoding="utf-8"))
    assert cfg["style_id"] == "guoman3d" and cfg["style_changed_at"] > old
    # ③过期（画风切换）、④⑤过期；①②不标
    sm = node_layer.stage_stale_map(p)
    assert sm["segment-prompts"]["stale"] is True
    assert sm["segment-prompts"]["upstream_label"] == "画风切换"
    assert sm["script-source"]["stale"] is False
    assert pd_auto.step_stale(p, "EP001", 4) is True
    assert pd_auto.step_stale(p, "EP001", 5) is True
    meta = c.get("/api/projects/pd_proj").json()
    assert meta["pd_step_stale"] == {"4": True, "5": True}
    # 同画风重选不刷新切换时间
    at = cfg["style_changed_at"]
    c.put("/api/projects/pd_proj/style", json={"style_id": "guoman3d"})
    cfg2 = json.loads((root / "pd_proj/short-drama.json").read_text(encoding="utf-8"))
    assert cfg2["style_changed_at"] == at


def test_style_injected_into_stages_assets_segments(env, monkeypatch):
    c, root = env
    from app import nodes as node_layer, pd_assets, pd_video, styles
    p = _proj(root)
    # ①②③文本阶段（Muse 任务）带默认画风
    for stage in ("script-source", "product-implant", "segment-prompts"):
        out = node_layer.create_stage_task(p, ep="EP001", stage=stage)
        assert "画风定版：超写实真人剧" in out["task"]["prompt"], stage
        assert "photorealistic live-action" in out["task"]["prompt"], stage
        assert out["task"]["style"]["style_id"] == "photoreal_drama"
    # ④设定图 Muse 任务带画风
    ep = root / "pd_proj/剧集/EP001"
    (ep / "视频提示词.md").write_text(SEG_DOC, encoding="utf-8")
    out = pd_assets.generate_assets(p, "EP001", suite="muse")
    assert out["results"][0]["status"] == "muse_task"
    tasks = [json.loads(f.read_text(encoding="utf-8"))
             for f in (ep / ".muse-tasks").glob("*.json")]
    asset_task = next(t for t in tasks if t["kind"] == "image")
    assert "超写实真人剧" in asset_task["prompt"]
    # ⑤段视频 Muse 任务带画风且不重复堆叠
    (ep / "设定图").mkdir(exist_ok=True)
    (ep / "设定图/s1_街道.jpg").write_bytes(b"jpg")
    seg = pd_video.create_segment_muse_task(p, "EP001", 1)
    assert seg["task"]["prompt"].count("画风硬约束：超写实真人剧") == 1
    # ⑤付费 API payload 组装带画风（mock client，不真实调用）
    seen = {}

    class FakeResp:
        def raise_for_status(self): pass
        def json(self): return {"output": {"task_id": "t1"}}
        text = "{}"

    class FakeClient:
        def post(self, url, headers=None, json=None):
            seen["payload"] = json
            return FakeResp()

    def fake_ciyuan(client, payload, out, progress_cb=None):
        seen["payload"] = payload
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"mp4")
        return {"task_id": "t1"}
    monkeypatch.setattr("app.pd_video.run_ciyuan_video", fake_ciyuan)
    from app.config import settings
    monkeypatch.setattr(settings, "ciyuanart_api_key", "test-key")
    res = pd_video.run_segment_api(p, "EP001", 1, model="seedance-2.5",
                             client=FakeClient())
    assert res["version"] >= 1
    assert "超写实真人剧" in json.dumps(seen["payload"], ensure_ascii=False)


def test_frontend_style_selector():
    web = Path(__file__).resolve().parent.parent / "web"
    js = adapter_source()
    assert "pdStyleSelect" in js and "画风已切换为" in js
    assert "🎨 画风：" in js  # 节点工作台画风徽标
    html = (web / "index.html").read_text(encoding="utf-8")
    assert "pd_step_stale" in html
