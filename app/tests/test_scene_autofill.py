"""场景登记自动填写：Muse 建看图任务/去重/回写解析/原配置提示切 Muse。tmp，不计费。"""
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
        d = root / pid / "输入" / "实景"
        d.mkdir(parents=True)
        (root / pid / "short-drama.json").write_text(json.dumps(
            {"title": pid, "owner": "boss", "generation_suite": suite}), encoding="utf-8")
        (d / "sunset.jpg").write_bytes(b"\xff\xd8\xff")
    monkeypatch.setattr(settings, "projects_root", root)
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"}).status_code == 200
    return c, root


def test_muse_creates_task_dedupes_and_parses_writeback(env):
    c, root = env
    r = c.post("/api/projects/muse_proj/scenes/autofill", json={"file": "sunset.jpg"})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    tid = r.json()["task_id"]
    tasks = list((root / "muse_proj/剧集/EP001/.muse-tasks").glob("*.json"))
    assert len(tasks) == 1
    m = json.loads(tasks[0].read_text(encoding="utf-8"))
    assert m["mode"] == "scene_autofill" and m["references"][0]["path"] == "输入/实景/sunset.jpg"
    assert "place" in m["prompt"] and m["target"]["path"] == "输入/场景自动填写/sunset.json"
    # 去重：再点不建新任务
    assert c.post("/api/projects/muse_proj/scenes/autofill",
                  json={"file": "sunset.jpg"}).json()["task_id"] == tid
    assert c.get("/api/projects/muse_proj/scenes/autofill?file=sunset.jpg").json()["status"] == "pending"
    # 巡检回写 JSON（带围栏也认）→ ready 三字段
    out = root / "muse_proj/输入/场景自动填写/sunset.json"
    out.write_text('```json\n{"place":"海边沙滩（面朝日落）","desc":"开阔海滩，远山，海面平静",'
                   '"anchor":"橙红日落、海平线居中、远山轮廓"}\n```', encoding="utf-8")
    d = c.get("/api/projects/muse_proj/scenes/autofill?file=sunset.jpg").json()
    assert d["status"] == "ready" and d["place"].startswith("海边沙滩") and "海平线" in d["anchor"]


def test_api_suite_prompts_switch_and_missing_photo(env):
    c, _ = env
    r = c.post("/api/projects/api_proj/scenes/autofill", json={"file": "sunset.jpg"})
    assert r.status_code == 400 and "Muse" in r.text
    r = c.post("/api/projects/muse_proj/scenes/autofill", json={"file": "nope.jpg"})
    assert r.status_code == 400 and "不存在" in r.text


def test_frontend_autofill_button():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "根据照片自动填写" in js and "scenes/autofill" in js and "extraAction" in js
    # appForm 必须真正渲染 extraAction 按钮（曾只有点击处理、底部漏渲染导致看不见）
    form = js.split("function _appFormOnce", 1)[1].split("window.appForm", 1)[0]
    assert 'data-cf="extra"' in form and "o.extraAction.label" in form
    assert "#appForm .cf-actions{position:sticky" in js


def test_frontend_autofill_immediate_feedback():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    # 点击立刻反馈：按钮变生成中+禁用、顶部横幅、状态框 sticky 可见、轮询报已等秒数
    assert "⏳ 生成中…" in js and "正在根据照片生成地点/描述/锚点" in js
    assert "#appForm .cf-err{display:none;position:sticky" in js
    assert "巡检生成中…已等" in js and "scrollIntoView" in js
    assert "notify('自动填写失败：" in js
    # 关弹窗不取消生成，文案不得误导用户以为必须留着弹窗
    assert "弹窗别关" not in js
    assert "可关弹窗，生成不取消；完成后重新打开选这张照片自动填入" in js


def test_autofill_writeback_done_no_confirm_and_stable_order(env):
    c, root = env
    tid = c.post("/api/projects/muse_proj/scenes/autofill",
                 json={"file": "sunset.jpg"}).json()["task_id"]
    out = root / "muse_proj/输入/场景自动填写/sunset.json"
    out.write_text('{"place":"海边沙滩","desc":"开阔海滩","anchor":"橙红日落"}',
                   encoding="utf-8")
    tasks = c.get("/api/projects/muse_proj/muse-tasks?ep=EP001").json()
    t = next(x for x in tasks if x["task_id"] == tid)
    assert t["status"] == "done"  # 回写即完成，不进待确认
    # 存量 awaiting 自动收尾
    f = root / f"muse_proj/剧集/EP001/.muse-tasks/{tid}.json"
    m = json.loads(f.read_text(encoding="utf-8")); m["status"] = "awaiting_confirm"
    f.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    tasks = c.get("/api/projects/muse_proj/muse-tasks?ep=EP001").json()
    assert next(x for x in tasks if x["task_id"] == tid)["status"] == "done"
    # 队列按创建时间稳定排序（新→旧）
    from app import nodes as node_layer
    from app.project import Project
    p = Project(root / "muse_proj")
    for i, ts in enumerate(("2026-12-12T10:00:00+08:00", "2026-12-12T12:00:00+08:00",
                            "2026-12-12T11:00:00+08:00")):
        (root / f"muse_proj/剧集/EP001/.muse-tasks/MT-ord{i}.json").write_text(
            json.dumps({"task_id": f"MT-ord{i}", "kind": "text", "status": "done",
                        "created_at": ts, "target": {"path": ""}}), encoding="utf-8")
    ids = [x["task_id"] for x in node_layer.list_muse_tasks(p, "EP001")
           if x["task_id"].startswith("MT-ord")]
    assert ids == ["MT-ord1", "MT-ord2", "MT-ord0"]


def test_frontend_queue_confirm_ux():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "max-height:360px" in js and "打开视频" in js  # 视频预览限高可打开/下载
    assert "scene_autofill" in js  # 自动填写不显示确认按钮
    assert "已自动建下一阶段任务" in js  # 确认后横幅说明
    assert "window.scrollTo(0, scrollY)" in js  # 确认后不跳位置
