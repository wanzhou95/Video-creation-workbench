"""画风定版：预设库/定版持久化/参考图识别/提示词注入/视觉设定兼容识别。tmp，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    for pid, suite in (("muse_proj", "muse"), ("api_proj", "api")):
        d = root / pid / "剧集" / "EP001"
        d.mkdir(parents=True)
        (root / pid / "short-drama.json").write_text(json.dumps(
            {"title": pid, "owner": "boss", "generation_suite": suite,
             "format": {"aspect_ratio": "16:9"}}), encoding="utf-8")
    monkeypatch.setattr(settings, "projects_root", root)
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"}).status_code == 200
    return c, root


def test_presets_and_lock_preset(env):
    c, root = env
    d = c.get("/api/projects/muse_proj/style").json()
    ids = [s["id"] for s in d["presets"]]
    assert {"photoreal", "guoman3d", "dongman2d", "anime", "pixar3d",
            "ink", "cyberpunk", "pixel"} <= set(ids)
    assert all(s["name"] and s["prompt"] and s["negative"] and s["desc"] for s in d["presets"])
    assert d["current"] is None and d["locked"] is False
    r = c.put("/api/projects/muse_proj/style", json={"style_id": "guoman3d"})
    assert r.status_code == 200 and r.json()["current"]["locked"] is True
    cfg = json.loads((root / "muse_proj/short-drama.json").read_text(encoding="utf-8"))
    assert cfg["style_id"] == "guoman3d" and "UE5" in cfg["style_prompt"]
    assert cfg["style_negative"] and "style_ref" in cfg
    assert c.put("/api/projects/muse_proj/style",
                 json={"style_id": "nope"}).status_code == 400
    # meta 带画风（工作室顶部按钮数据源）
    meta = c.get("/api/projects/muse_proj").json()
    assert meta["style"]["current"]["name"] == "国漫3D半写实仿真人"


def test_visual_doc_compat_detect_no_overwrite(env):
    c, root = env
    doc = root / "muse_proj/剧集/EP001/视觉设定.md"
    doc.write_text("# 视觉设定\n- 制作形态：3D国漫半写实仿真人 · 16:9\n", encoding="utf-8")
    before = (root / "muse_proj/short-drama.json").read_text(encoding="utf-8")
    d = c.get("/api/projects/muse_proj/style").json()
    assert d["current"]["style_id"] == "guoman3d"
    assert d["current"]["source"] == "visual_doc" and d["locked"] is False
    # 兼容识别不写项目数据
    assert (root / "muse_proj/short-drama.json").read_text(encoding="utf-8") == before


def test_style_detect_task_writeback_and_custom_lock(env):
    c, root = env
    r = c.post("/api/projects/muse_proj/style/detect",
               files={"file": ("ref.png", b"\x89PNG", "image/png")})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    rel = r.json()["file"]
    assert rel == "输入/画风参考/ref.png"
    tasks = list((root / "muse_proj/剧集/EP001/.muse-tasks").glob("*.json"))
    m = json.loads(tasks[0].read_text(encoding="utf-8"))
    assert m["mode"] == "style_detect" and m["references"][0]["path"] == rel
    assert "color_light" in m["prompt"] and "line_texture" in m["prompt"]
    # 巡检回写 → ready 预览；队列回写即 done 不待确认
    out = root / "muse_proj/输入/画风识别/ref.json"
    out.write_text(json.dumps({"name": "水墨国风", "prompt": "ink wash painting",
                               "negative": "photorealistic", "color_light": "淡墨青灰",
                               "line_texture": "飞白笔触", "desc": "武侠"}, ensure_ascii=False),
                   encoding="utf-8")
    d = c.get(f"/api/projects/muse_proj/style/detect?file={rel}").json()
    assert d["status"] == "ready" and d["name"] == "水墨国风" and d["color_light"] == "淡墨青灰"
    q = c.get("/api/projects/muse_proj/muse-tasks?ep=EP001").json()
    assert next(t for t in q if t["task_id"] == r.json()["task_id"])["status"] == "done"
    # 预览确认后定版自定义
    r2 = c.put("/api/projects/muse_proj/style", json={
        "style_id": "custom", "name": d["name"], "prompt": d["prompt"],
        "negative": d["negative"], "color_light": d["color_light"],
        "line_texture": d["line_texture"], "ref": rel, "source": "reference_detect"})
    assert r2.status_code == 200
    cfg = json.loads((root / "muse_proj/short-drama.json").read_text(encoding="utf-8"))
    assert cfg["style_id"] == "custom" and cfg["style_ref"] == rel
    assert cfg["style_source"] == "reference_detect"


def test_style_detect_api_suite_prompts_switch(env):
    c, _ = env
    r = c.post("/api/projects/api_proj/style/detect",
               files={"file": ("ref.png", b"\x89PNG", "image/png")})
    assert r.status_code == 400 and "Muse" in r.text


def test_style_injection_stage_and_media(env):
    c, root = env
    from app import nodes as node_layer, styles
    from app.project import Project
    p = Project(root / "muse_proj")
    # 未定版：视觉设定阶段简报提示先定版
    assert "画风未定版" in styles.style_brief(styles.project_style(p))
    styles.set_project_style(p, style_id="photoreal")
    # 文本阶段任务：prompt 带风格块、清单带 style
    out = node_layer.create_stage_task(p, ep="EP001", stage="assets")
    t = out["task"]
    assert "画风定版：超写实真人" in t["prompt"] and "photorealistic" in t["prompt"]
    assert t["style"]["style_id"] == "photoreal"
    # 图片/视频 Muse 任务：prompt 自动带风格块、negative 与 style 落清单、不重复注入
    r = node_layer.generate(p, ep="EP001", suite="muse", kind="image",
                            mode="text_to_image", prompt="一个女孩站在海边",
                            category="scene", name="海边")
    task = r["task"]
    assert "photorealistic" in task["prompt"] and task["negative_prompt"]
    assert task["style"]["name"] == "超写实真人"
    once = styles.apply_style_to_prompt(task["prompt"], styles.project_style(p))
    assert once == task["prompt"]
    # 原配置视频 job 组装带画风（preview/mock，不计费）
    from app import media
    plan = media.ShotPlan(shot="SHOT-EP001-01", title="t", duration=5, move="",
                          start="海边日落", action="", end="", first_frame_prompt="")
    job = media.build_video_job(p, plan, ep="EP001", run_id="t1",
                                resolution="480P", provider="wan3")
    assert "photorealistic" in job["prompt"] and job["style"]["style_id"] == "photoreal"


def test_frontend_style_entry():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "addStyleButton" in js and "openStylePicker" in js
    assert "🎨 画风" in js and "画风未定版" in js and "上传参考图识别画风" in js
    assert "/style/detect" in js and "可关弹窗，生成不取消" in js
    assert "style_detect" in js  # 队列不显示确认按钮
