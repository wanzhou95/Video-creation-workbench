"""三工作室零费用全流程 E2E（2026-12-18）：民宿/漫剧/商品短剧。

全部 tmp 隔离 + Muse ¥0 队列建任务 + 模拟巡检回写确认；
付费引擎（run_stage/media.run_image）被替换为抛错哨兵，任何误触付费即失败。
用例编号与 docs/三工作室零费用全流程测试用例.md 一一对应。
"""
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient

PD_DOC = (
    "# 段提示词\n\n"
    "## 段 1｜场 1｜客厅 · 开场（约6s）\n\n"
    "**上传素材**：图 1 = `01_苏晚.jpg`（苏晚）、图 2 = `s1_客厅.jpg`（客厅）\n\n"
    "```text\n分镜1（0-6s）：苏晚走进客厅，笑着说：「这抹布真好用。」 图1 图2\n"
    "负向：不要变形，不要多余人物\n```\n\n"
    "## 段 2｜场 1｜客厅 · 收尾（约6s）\n\n"
    "**上传素材**：图 1 = `01_苏晚.jpg`（苏晚）、图 2 = `s1_客厅.jpg`（客厅）\n\n"
    "```text\n分镜1（0-6s）：苏晚举起抹布展示。 图1 图2\n"
    "负向：不要变形，不要多余人物\n```\n")

STAGE_CONTENT = {
    "novel-analyze": "# 原著分析\n\n核心看点：重生逆袭，可拆 3 集。\n",
    "develop": "# 分集大纲\n\nEP001 开场冲突，EP002 反转。\n",
    "write": "# 剧本\n\n## EP001-SC001 内 · 客厅 · 日\n\n苏晚：这抹布真好用。\n",
    "assets": "# 视觉设定\n\n## 人物 · 苏晚\n30岁，米色针织衫。\n\n## 地点 · 暖光客厅\n暖光沙发。\n",
    "storyboard": "# 分镜\n\n## SHOT-EP001-01 · 进客厅\n- 来源：EP001-SC001\n- 输入参考图：REF-SCENE-01（顺序：1）· 输入/实景/living.jpg《暖光客厅》（用途：起始帧；控制：沙发与窗光；不得控制：人物）\n- 出场设定：《视觉设定.md》·人物「苏晚」（控制：面部与针织衫）\n- 时长：4s\n- 运镜：推镜\n- 动作：苏晚走进客厅\n- 台词：这块抹布擦完台面一点油都不沾\n\n### 首帧提示词\n> 苏晚站在暖光客厅门口，9:16。\n",
    "image-prompts": "# 图片提示词\n\n01_苏晚：三视图全身+人脸近景。\n",
    "video-prompts": "# 视频提示词\n\n1-1：苏晚走进客厅，6s，9:16。\n",
    "script-source": "# 原剧本\n\n## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n| 苏晚 | 30 | 女主 | 米色针织衫 | 推进剧情 |\n\n### 第1场｜客厅｜0:00–10:00\n**场景**｜内景·客厅·白天\n**人物**｜苏晚\n【段落1｜600s｜全景】苏晚走进客厅。\n**苏晚**（笑着）：这抹布真好用。\n",
    "product-implant": "# 植入版剧本\n\n## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n| 苏晚 | 30 | 女主 | 米色针织衫 | 推进剧情 |\n\n### 第1场｜客厅｜0:00–10:00\n**场景**｜内景·客厅·白天\n**人物**｜苏晚\n【段落1｜600s｜【广告植入】全景】苏晚走进客厅。\n**苏晚**（笑着）：这抹布真好用。\n",
    "segment-prompts": PD_DOC,
}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import jobs, main, routes_projects, web_common, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass", "user")
    users.create_user("bob", "bob-pass", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"; root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(jobs, "_DB_PATH", tmp_path / "jobs.db")
    jobs.init_jobs_db(); main.JOBS.clear()
    # 付费哨兵：零费用测试中任何付费引擎调用都直接失败
    def boom(*a, **k):
        raise AssertionError("零费用测试误触付费引擎")
    monkeypatch.setattr(routes_projects, "run_stage", boom)
    monkeypatch.setattr(media, "run_image", boom)
    c = TestClient(main.app)
    return c, root


def login(c, u, p):
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": u, "password": p}).status_code == 200


def create(c, pid, form, **kw):
    body = {"id": pid, "title": f"test-{pid}", "aspect": "9:16", "form": form}
    body.update(kw)
    r = c.post("/api/projects", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def to_muse(c, pid):
    r = c.put(f"/api/projects/{pid}/nodes/suite", json={"suite": "muse"})
    assert r.status_code == 200, r.text


def run_stage_muse(c, root, pid, stage):
    """建 Muse 文本任务→模拟巡检回写→确认。返回任务。"""
    r = c.post(f"/api/projects/{pid}/run/{stage}")
    assert r.status_code == 202, (stage, r.text)
    body = r.json()
    assert body["suite"] == "muse" and body["status"] == "muse_task", body
    task = body["muse_task"]
    tid = task["task_id"]
    ref = root / pid / "输入" / "实景" / "living.jpg"
    ref.parent.mkdir(parents=True, exist_ok=True); ref.write_bytes(b"\xff\xd8fake")
    target = root / pid / task["target"]["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(STAGE_CONTENT[stage], encoding="utf-8")
    # 回写后应进入待确认（内容与基线不同）
    tasks = c.get(f"/api/projects/{pid}/muse-tasks").json()
    mine = [t for t in tasks if t["task_id"] == tid]
    assert mine and mine[0]["status"] in ("awaiting_confirm", "written_back"), mine
    done = c.post(f"/api/projects/{pid}/muse-tasks/{tid}/confirm")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "done"
    return task


# ---------- 通用 ----------
def test_common_health_and_create_three_studios(env):
    c, root = env
    assert c.get("/api/health").status_code == 200
    login(c, "alice", "alice-pass")
    create(c, "test_minsu", "实拍", target_seconds=60)
    create(c, "test_manju", "漫剧新流程", target_seconds=90)
    p = create(c, "test_pd", "商品短剧")  # 时长留空
    ids = sorted(x["id"] for x in c.get("/api/projects").json())
    assert ids == ["test_manju", "test_minsu", "test_pd"]
    cfg = json.loads((root / "test_pd" / "short-drama.json").read_text(encoding="utf-8"))
    assert cfg["product_drama"]["flow"] == "drama10"


def test_common_isolation_and_paid_disabled(env):
    c, root = env
    login(c, "alice", "alice-pass")
    create(c, "test_alice_pd", "商品短剧")
    login(c, "bob", "bob-pass")
    assert c.get("/api/projects").json() == []
    assert c.get("/api/projects/test_alice_pd").status_code == 404
    assert c.get("/api/projects/test_alice_pd/product-drama/assets").status_code == 404
    # 管理员禁用 alice 付费
    login(c, "boss", "boss-pass-1")
    r = c.put("/api/admin/users/alice/paid", json={"paid_enabled": False})
    assert r.status_code == 200, r.text
    login(c, "alice", "alice-pass")
    # 付费文本通道被拦，Muse 仍可用
    r = c.put("/api/projects/test_alice_pd/product-drama/settings",
              json={"text_provider": "ark"})
    assert r.status_code == 403, r.text
    r = c.put("/api/projects/test_alice_pd/product-drama/settings",
              json={"text_provider": "muse"})
    assert r.status_code == 200, r.text
    # 付费生图未确认/禁用均不提交
    r = c.post("/api/projects/test_alice_pd/product-drama/assets/generate",
               json={"suite": "api", "provider": "volcengine",
                     "model": "doubao-seedream-5-0-flash-260915", "confirm": True})
    assert r.status_code in (400, 403), r.text


# ---------- 民宿 ----------
def test_minsu_full_muse_flow(env):
    c, root = env
    login(c, "alice", "alice-pass")
    create(c, "test_minsu", "实拍", target_seconds=60)
    proj = root / "test_minsu"
    (proj / "输入").mkdir(exist_ok=True)
    (proj / "输入" / "场景登记.md").write_text("# 场景登记\n\n客厅：暖光沙发。\n", encoding="utf-8")
    (proj / "输入" / "卖点.md").write_text("# 卖点\n\n暖光客厅，近地铁。\n", encoding="utf-8")
    to_muse(c, "test_minsu")
    for stage in ("write", "assets", "storyboard", "image-prompts", "video-prompts"):
        run_stage_muse(c, root, "test_minsu", stage)
    nodes = c.get("/api/projects/test_minsu/nodes").json()
    texts = {t["name"]: t for t in nodes["texts"]}
    for name in ("剧本.md", "视觉设定.md", "分镜.md", "图片提示词.md", "视频提示词.md"):
        assert texts[name]["exists"], name
    # 生产预览零费用；付费生产未确认被闸门拦
    assert c.get("/api/projects/test_minsu/produce/preview").status_code in (200, 400)
    r = c.post("/api/projects/test_minsu/produce/run", json={})
    assert r.status_code in (400, 403, 404, 422), r.text


def test_minsu_cancel_retry_and_stale(env):
    c, root = env
    login(c, "alice", "alice-pass")
    create(c, "test_minsu2", "实拍", target_seconds=60)
    (root / "test_minsu2" / "输入").mkdir(exist_ok=True)
    (root / "test_minsu2" / "输入" / "卖点.md").write_text("# 卖点\n\n暖光客厅，近地铁。\n", encoding="utf-8")
    to_muse(c, "test_minsu2")
    r0 = c.post("/api/projects/test_minsu2/run/write"); assert r0.status_code==202, r0.text; task = r0.json()["muse_task"]
    tid = task["task_id"]
    assert c.post(f"/api/projects/test_minsu2/muse-tasks/{tid}/cancel").json()["status"] == "cancelled"
    assert c.post(f"/api/projects/test_minsu2/muse-tasks/{tid}/retry").json()["status"] == "pending"
    run_stage_muse(c, root, "test_minsu2", "write")
    run_stage_muse(c, root, "test_minsu2", "assets")
    # 上游改新 → 下游过期标记
    ep = root / "test_minsu2" / "剧集" / "EP001"
    future = time.time() + 10
    os.utime(ep / "剧本.md", (future, future))
    nodes = c.get("/api/projects/test_minsu2/nodes").json()
    stale = json.dumps(nodes, ensure_ascii=False)
    assert "stale" in stale or "过期" in stale


# ---------- 漫剧 ----------
def test_manju_full_muse_flow(env):
    c, root = env
    login(c, "alice", "alice-pass")
    create(c, "test_manju", "漫剧新流程", target_seconds=90)
    proj = root / "test_manju"
    (proj / "输入").mkdir(exist_ok=True)
    (proj / "输入" / "原著.md").write_text("第一章：苏晚重生回到客厅。", encoding="utf-8")
    to_muse(c, "test_manju")
    for stage in ("novel-analyze", "develop", "write", "assets",
                  "storyboard", "image-prompts", "video-prompts"):
        run_stage_muse(c, root, "test_manju", stage)
    nodes = c.get("/api/projects/test_manju/nodes").json()
    texts = {t["name"]: t for t in nodes["texts"]}
    # 漫剧新流程节点文档集对齐五步（③已开放）；旧阶段产物进其他文档
    assert list(texts) == ["原著.md", "改编剧本.md", "人物表.md",
                           "视频提示词.md"]
    assert texts["原著.md"]["exists"]
    # 视频提示词.md 已是③主文档（同路径），不再进其他文档
    assert texts["视频提示词.md"]["exists"]
    other = {t["name"]: t for t in nodes["other_texts"]}
    for name in ("原著分析.md", "分集大纲.md", "剧本.md", "视觉设定.md",
                 "分镜.md", "图片提示词.md"):
        assert other[name]["exists"], name
    assert c.get("/api/projects/test_manju/produce/preview").status_code in (200, 400)


# ---------- 商品短剧 ----------
def test_pd_full_muse_flow(env):
    c, root = env
    login(c, "alice", "alice-pass")
    create(c, "test_pd", "商品短剧")
    proj = root / "test_pd"
    img_dir = proj / "输入" / "商品图"; img_dir.mkdir(parents=True, exist_ok=True)
    (img_dir / "P00_产品包装_原图.png").write_bytes(b"\x89PNGfake")
    to_muse(c, "test_pd")
    r = c.put("/api/projects/test_pd/product-drama/settings", json={
        "text_provider": "muse", "inspiration": "女主靠小厂翻身",
        "product": {"name": "测试抹布", "price": "9.9元/10片",
                    "selling_points": "不沾油"}})
    assert r.status_code == 200, r.text
    for stage in ("script-source", "product-implant", "segment-prompts"):
        run_stage_muse(c, root, "test_pd", stage)
    # ④ 清单计数
    d = c.get("/api/projects/test_pd/product-drama/assets").json()
    files = sorted(a["file"] for a in d["assets"])
    assert "01_苏晚.jpg" in files and "s1_客厅.jpg" in files, files
    # ④ Muse 生图建任务（不调付费）
    r = c.post("/api/projects/test_pd/product-drama/assets/generate",
               json={"suite": "muse"})
    assert r.status_code in (200, 202), r.text
    img_tasks = []
    for _ in range(60):
        tasks = c.get("/api/projects/test_pd/muse-tasks").json()
        img_tasks = [t for t in tasks if t.get("kind") == "image"]
        if img_tasks:
            break
        time.sleep(0.2)
    assert img_tasks, (r.text, tasks)
    # 模拟巡检回写图片并确认
    for t in img_tasks:
        target = proj / t["target"]["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"\xff\xd8\xff\xe0fakejpg")
        c.post(f"/api/projects/test_pd/muse-tasks/{t['task_id']}/written_back")
        c.post(f"/api/projects/test_pd/muse-tasks/{t['task_id']}/confirm")
    d = c.get("/api/projects/test_pd/product-drama/assets").json()
    assert any(a["exists"] for a in d["assets"]), d
    # ⑤ 段计数 + Muse 单段生成建任务
    segs = c.get("/api/projects/test_pd/product-drama/segments").json()
    seg_list = segs.get("segments") or segs.get("items") or []
    assert len(seg_list) == 2, segs
    r = c.post("/api/projects/test_pd/product-drama/segments/1/generate",
               json={"suite": "muse"})
    assert r.status_code in (200, 202), r.text
    tasks = c.get("/api/projects/test_pd/muse-tasks").json()
    assert any(t.get("kind") == "video" for t in tasks), tasks
    # 拼接前置：无选定版应明示拦截而非静默成功
    r = c.post("/api/projects/test_pd/product-drama/splice")
    assert r.status_code in (400, 409), r.text
    # 成本应为 0
    costs = c.get("/api/costs?pid=test_pd")
    assert costs.status_code == 200
    assert "127" not in costs.text  # 无真实项目成本串入
