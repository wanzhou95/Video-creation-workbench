"""阶段生成确认/取消：确认前不触发（前端接线）、取消后不回写、快照恢复、Muse 已回写不可取消。mock。"""
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient


def test_engine_cancel_before_start_never_calls_llm(tmp_path):
    from app.engine import run_stage
    from app.project import Project

    p = Project.init(tmp_path / "proj", title="取消测试", aspect="9:16")
    p.scaffold_episode("EP001", title="取消测试")
    ev = threading.Event()
    ev.set()

    class Boom:
        def chat(self, messages, tools):
            raise AssertionError("已取消不许调模型")

    r = run_stage(p, "EP001", "script-source", "简报", client=Boom(),
                  cancel_event=ev)
    assert r.cancelled and not r.ok
    assert not (p.ep_dir("EP001") / "原剧本.md").exists()


def test_engine_cancel_during_chat_blocks_write(tmp_path):
    from app.engine import run_stage
    from app.llm import Reply, ToolCall
    from app.project import Project

    p = Project.init(tmp_path / "proj", title="取消测试", aspect="9:16")
    p.scaffold_episode("EP001", title="取消测试")
    target = p.ep_dir("EP001") / "原剧本.md"
    target.write_text("# 旧原剧本\n", encoding="utf-8")
    ev = threading.Event()

    class Cancelling:
        def chat(self, messages, tools):
            ev.set()   # 模拟用户在模型调用期间点取消
            return Reply(text="", usage={"prompt": 10, "completion": 5},
                         tool_calls=[ToolCall(id="1", name="write_file", arguments={
                             "path": "剧集/EP001/原剧本.md", "content": "# 新剧本\n"})])

    r = run_stage(p, "EP001", "script-source", "简报", client=Cancelling(),
                  cancel_event=ev)
    assert r.cancelled
    assert target.read_text(encoding="utf-8") == "# 旧原剧本\n"   # 写文件被拦


def test_run_job_cancel_restores_snapshot(tmp_path, monkeypatch):
    from app import main
    from app.config import settings
    from app.engine import StageResult

    root = tmp_path / "projects"
    ep_dir = root / "pd1" / "剧集" / "EP001"
    ep_dir.mkdir(parents=True)
    target = ep_dir / "原剧本.md"
    target.write_text("# 生成前内容\n", encoding="utf-8")
    monkeypatch.setattr(settings, "projects_root", root)

    def fake_run_stage(p, ep, stage, brief, **kw):
        # 模拟引擎已写半成品后才收到取消
        (p.ep_dir(ep) / "原剧本.md").write_text("# 半成品\n", encoding="utf-8")
        kw["cancel_event"].set()
        return StageResult(stage=stage, ok=False, turns=1, target="原剧本.md",
                           cancelled=True)

    monkeypatch.setattr(main, "run_stage", fake_run_stage)
    main.JOBS["canceljob1"] = {"id": "canceljob1", "stage": "script-source",
                               "episode": "EP001", "status": "running",
                               "pid": "pd1", "started": 0}
    main._JOB_CANCEL["canceljob1"] = threading.Event()
    main._run_job("canceljob1", "pd1", "EP001", "script-source")
    job = main.JOBS["canceljob1"]
    assert job["status"] == "cancelled"
    assert target.read_text(encoding="utf-8") == "# 生成前内容\n"   # 快照恢复
    assert "canceljob1" not in main._JOB_CANCEL


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, media, users
    from app.config import settings
    users.create_user("boss3", "boss-pass-3", "admin")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss3",
                                      "password": "boss-pass-3"}).status_code == 200
    assert c.post("/api/projects", json={"id": "manju_c", "title": "漫剧C",
                                         "aspect": "9:16", "target_seconds": 90,
                                         "form": "二维动态漫"}).status_code == 201
    proj = root / "manju_c"
    (proj / "输入").mkdir(exist_ok=True)
    (proj / "输入" / "原著.md").write_text("第一章。", encoding="utf-8")
    (proj / "剧集" / "EP001").mkdir(parents=True, exist_ok=True)
    return c, proj


def test_muse_cancel_pending_ok_written_back_rejected(env):
    c, proj = env
    c.put("/api/projects/manju_c/nodes/suite", json={"suite": "muse"})
    task = c.post("/api/projects/manju_c/run/write").json()["muse_task"]
    tid = task["task_id"]
    # pending 可取消
    assert c.post(f"/api/projects/manju_c/muse-tasks/{tid}/cancel").json()["status"] == "cancelled"
    # 重建并回写后不可取消
    assert c.post(f"/api/projects/manju_c/muse-tasks/{tid}/retry").json()["status"] == "pending"
    assert c.post(f"/api/projects/manju_c/muse-tasks/{tid}/claim").json()["status"] == "claimed"
    target = proj / task["target"]["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# 剧本\n\n## SC001 海边\n", encoding="utf-8")
    assert c.post(f"/api/projects/manju_c/muse-tasks/{tid}/written_back").json()["status"] in (
        "written_back", "awaiting_confirm")
    r = c.post(f"/api/projects/manju_c/muse-tasks/{tid}/cancel")
    assert r.status_code == 400 and "已回写" in r.text


def test_frontend_confirm_before_trigger_and_cancel_button():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    # 确认框在真正提交 /run/ 之前，取消确认直接 return 不触发
    i_confirm = adapter.index("await askStageConfirm(stage, label, btn, opts)")
    i_run = adapter.index("/run/${stage}")
    assert i_confirm < i_run
    assert "已取消，未触发生成" in adapter
    # 确认框内容：模型/费用/输入来源/覆盖警告
    for kw in ("原配置文本 API", "按文本 token 计费", "输入来源", "目标时长",
               "目标视频模型", "将重新生成并覆盖", "建 Muse 任务（¥0"):
        assert kw in adapter, kw
    # 生成中取消按钮 + 取消状态处理 + 已回写不可取消说明
    assert "genCancelBtn" in adapter and "取消生成" in adapter
    assert "j.status === 'cancelled'" in adapter
    assert "已回写不可取消" in adapter
    # 已有确认的入口不重复弹框
    assert "skipConfirm: true" in adapter
