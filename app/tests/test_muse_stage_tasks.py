"""全流程 Muse 半自动：文本阶段建任务不调 LLM、回写确认、取消重试、原配置不受影响。tmp/mock。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, media, users
    from app.config import settings
    users.create_user("boss2", "boss-pass-2", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"; root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss2", "password": "boss-pass-2"}).status_code == 200
    assert c.post("/api/projects", json={"id": "manju_m", "title": "漫剧Muse",
                                         "aspect": "9:16", "target_seconds": 90,
                                         "form": "漫剧新流程"}).status_code == 201
    proj = root / "manju_m"
    (proj / "输入").mkdir(exist_ok=True)
    (proj / "输入" / "原著.md").write_text("第一章 公路求生，戚许抱起矿泉水。", encoding="utf-8")
    (proj / "剧集" / "EP001").mkdir(parents=True, exist_ok=True)
    return c, proj


def test_muse_suite_stage_creates_text_task_no_llm(env, monkeypatch):
    c, proj = env
    from app import main, routes_projects, web_common
    def boom(*a, **k):
        raise AssertionError("Muse 套文本阶段不许调 LLM 引擎")
    monkeypatch.setattr(routes_projects, "run_stage", boom)
    c.put("/api/projects/manju_m/nodes/suite", json={"suite": "muse"})
    r = c.post("/api/projects/manju_m/run/novel-analyze")
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["suite"] == "muse" and body["status"] == "muse_task" and body["created"]
    task = body["muse_task"]
    assert task["kind"] == "text" and task["stage"] == "novel-analyze"
    assert task["target"]["path"] == "项目开发/source-analysis/triage.md"
    assert task["expected_output"]["path"] == task["target"]["path"]
    assert any(i["path"] == "输入/原著.md" and "公路求生" in i["summary"] for i in task["inputs"])
    assert task["skill"]["name"] and task["checker"]["rules"]
    # 清单落盘 + 统一队列可见 + 重复点击不重复建
    assert list((proj / "剧集/EP001/.muse-tasks").glob("*.json"))
    r2 = c.post("/api/projects/manju_m/run/novel-analyze")
    assert r2.json()["created"] is False
    tasks = c.get("/api/projects/manju_m/muse-tasks").json()
    assert len(tasks) == 1 and tasks[0]["status"] == "pending" and tasks[0]["claimable"]
    detail = c.get(f"/api/projects/manju_m/muse-tasks/{task['task_id']}").json()
    assert detail["prompt"] and "triage.md" in detail["prompt"]


def test_writeback_confirm_and_auto_next(env):
    c, proj = env
    c.put("/api/projects/manju_m/nodes/suite", json={"suite": "muse"})
    task = c.post("/api/projects/manju_m/run/novel-analyze").json()["muse_task"]
    tid = task["task_id"]
    # 未回写不能确认
    assert c.post(f"/api/projects/manju_m/muse-tasks/{tid}/confirm").status_code == 400
    assert c.post(f"/api/projects/manju_m/muse-tasks/{tid}/claim").json()["status"] == "claimed"
    assert c.post(f"/api/projects/manju_m/muse-tasks/{tid}/generating").json()["status"] == "generating"
    # 旁聊回写目标文档
    target = proj / task["target"]["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# 原著快评\n\n可拆，核心看点是重生选车。\n", encoding="utf-8")
    assert c.post(f"/api/projects/manju_m/muse-tasks/{tid}/written_back").json()["status"] in (
        "written_back", "awaiting_confirm")
    done = c.post(f"/api/projects/manju_m/muse-tasks/{tid}/confirm").json()
    assert done["status"] == "done"
    # auto_next：自动建 develop 任务
    assert done["next_task"]["stage"] == "develop" and done["next_task"]["created"]
    st = c.get("/api/projects/manju_m/stage-task/develop").json()
    assert st["task"]["status"] == "pending"
    assert st["task"]["target"]["path"] == "项目开发/creative-brief.md"


def test_cancel_retry_and_rerun_baseline(env):
    c, proj = env
    c.put("/api/projects/manju_m/nodes/suite", json={"suite": "muse"})
    # 目标已存在（重跑）：建任务不应立刻误报待确认
    target = proj / "剧集/EP001/剧本.md"
    target.write_text("# 旧剧本\n", encoding="utf-8")
    task = c.post("/api/projects/manju_m/run/write").json()["muse_task"]
    tasks = c.get("/api/projects/manju_m/muse-tasks").json()
    assert tasks[0]["status"] == "pending"
    tid = task["task_id"]
    assert c.post(f"/api/projects/manju_m/muse-tasks/{tid}/cancel").json()["status"] == "cancelled"
    assert c.post(f"/api/projects/manju_m/muse-tasks/{tid}/retry").json()["status"] == "pending"
    target.write_text("# 新剧本\n\n## SC001 公路\n", encoding="utf-8")
    tasks = c.get("/api/projects/manju_m/muse-tasks").json()
    assert tasks[0]["status"] == "awaiting_confirm"


def test_root_stage_docs_readable_and_in_node_texts(env):
    """节点文本读 creative-brief 路径一致；漫剧新流程文档集对齐五步。"""
    c, proj = env
    brief = proj / "项目开发/creative-brief.md"
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text("# 分集大纲\n\n共 11 集。\n", encoding="utf-8")
    got = c.get("/api/projects/manju_m/docs/项目开发/creative-brief.md").json()
    assert got["exists"] and "11 集" in got["content"]
    assert c.get("/api/projects/manju_m/docs/分集地图.md").json()["exists"]
    nodes = c.get("/api/projects/manju_m/nodes").json()
    texts = {t["name"]: t for t in nodes["texts"]}
    # 漫剧新流程节点文档集对齐五步（③已开放）：①原著/②改编+共享人物表/③段提示词；
    # 旧阶段文档真实存在时进「其他文档」，不冒充五步步骤
    assert list(texts) == ["原著.md", "改编剧本.md", "人物表.md",
                           "视频提示词.md"]
    assert texts["改编剧本.md"]["stage"] == "manju-adapt"
    other = {t["name"]: t for t in nodes["other_texts"]}
    assert other["分集大纲.md"]["exists"] and "11 集" in other["分集大纲.md"]["content"]
    assert other["分集大纲.md"]["stage"] == "develop"


def test_api_suite_stage_unchanged(env, monkeypatch):
    c, proj = env
    from app import main, routes_projects, web_common
    from app.engine import StageResult
    monkeypatch.setattr(routes_projects, "run_stage",
                        lambda *a, **k: StageResult(stage=a[2], ok=True, turns=1, target="x"))
    c.put("/api/projects/manju_m/nodes/suite", json={"suite": "api", "provider": "wan3"})
    r = c.post("/api/projects/manju_m/run/write")
    assert r.status_code == 202
    body = r.json()
    assert body["suite"] == "api" and body["stage_label"] == "剧本" and body["model"]
    # 轮询反馈字段
    import time
    for _ in range(50):
        j = c.get(f"/api/jobs/{body['id']}").json()
        if j["status"] != "running":
            break
        time.sleep(0.05)
    assert j["status"] == "done" and j["events_tail"] and "log_tail" in j
    assert c.get("/api/projects/manju_m/muse-tasks").json() == []


def test_stage_task_status_returns_newest_not_oldest(env):
    """回归：任务列表新→旧排序，stage-task 必须返回最新任务。

    曾误取最旧任务（已 done），重生剧本待确认时阶段页状态条不显示、
    页面看不到重新生成内容。"""
    c, proj = env
    c.put("/api/projects/manju_m/nodes/suite", json={"suite": "muse"})
    target = proj / "剧集/EP001/剧本.md"
    target.write_text("# 旧剧本\n", encoding="utf-8")
    old = c.post("/api/projects/manju_m/run/write").json()["muse_task"]
    # pending 可取消；已回写（awaiting_confirm）不可取消，见 test_stage_confirm_cancel
    assert c.post(f"/api/projects/manju_m/muse-tasks/{old['task_id']}/cancel").json()["status"] == "cancelled"
    target.write_text("# 第一版剧本\n\n## SC001 公路\n", encoding="utf-8")
    # 重新生成：新建 write 任务并回写新版
    new = c.post("/api/projects/manju_m/run/write").json()["muse_task"]
    assert new["task_id"] != old["task_id"]
    target.write_text("# 重新生成剧本\n\n## SC001 海边\n", encoding="utf-8")
    st = c.get("/api/projects/manju_m/stage-task/write").json()
    assert st["task"]["task_id"] == new["task_id"]
    assert st["task"]["status"] == "awaiting_confirm"
    # 前端防缓存 + 无任务时轮询等新任务出现（回写后自动刷新文档）
    adapter = adapter_source()
    assert "cache: 'no-store'" in adapter
    assert "museStageWatch" in adapter
