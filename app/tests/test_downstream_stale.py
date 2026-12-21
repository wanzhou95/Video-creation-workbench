"""改上游后：确认不被旧下游拦截、下游标记过期、可选一键重生/只确认。tmp/mock。"""
import os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient

from app.checker import stage_relevant_errors
from app.tests._adapter_src import adapter_source

SC007 = ("ERROR: 分镜.md: 场景 EP001-SC007 没有对应镜头；"
         "要拍就写进某一镜的来源，不拍就写进未拍场次并给理由")


def test_script_confirm_not_blocked_by_storyboard_scene_gap():
    assert stage_relevant_errors("write", [SC007]) == []
    assert stage_relevant_errors("storyboard", [SC007]) == [SC007]
    own = "ERROR: 剧本.md: EP001-SC001 缺少场次标题"
    assert stage_relevant_errors("write", [SC007, own]) == [own]


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, media, users
    from app.config import settings
    users.create_user("boss3", "boss-pass-3", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"; root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss3", "password": "boss-pass-3"}).status_code == 200
    assert c.post("/api/projects", json={"id": "minsu_s", "title": "三沙测试",
                                         "aspect": "16:9", "target_seconds": 60,
                                         "form": "实拍"}).status_code == 201
    proj = root / "minsu_s"
    ep = proj / "剧集" / "EP001"; ep.mkdir(parents=True, exist_ok=True)
    old = time.time() - 3600
    for name in ("视觉设定.md", "分镜.md", "图片提示词.md", "视频提示词.md"):
        f = ep / name
        f.write_text(f"# 旧{name}\n\n旧版本内容，足够长。\n", encoding="utf-8")
        os.utime(f, (old, old))
    (ep / "剧本.md").write_text("# EP001 旧剧本\n", encoding="utf-8")
    os.utime(ep / "剧本.md", (old, old))
    return c, proj


def test_stale_map_and_confirm_choices(env):
    c, proj = env
    c.put("/api/projects/minsu_s/nodes/suite", json={"suite": "muse"})
    task = c.post("/api/projects/minsu_s/run/write").json()["muse_task"]
    tid = task["task_id"]
    # 一句话改剧本回写：新剧本 7 场，旧分镜只覆盖 6 场
    script = "# EP001 推开门，就是海\n\n" + "".join(
        f"## EP001-SC00{i} 外 · 海边场景{i} · 白天\n\n客人走进画面，看海。\n\n"
        for i in range(1, 8))
    (proj / "剧集/EP001/剧本.md").write_text(script, encoding="utf-8")
    # 下游过期判定（meta 供步骤条黄点）
    meta = c.get("/api/projects/minsu_s").json()
    stale = meta["stage_stale"]
    assert stale["assets"]["stale"] and stale["storyboard"]["stale"]
    assert stale["video-prompts"]["upstream_label"] == "剧本"
    assert not stale["write"]["stale"]
    # 只确认不重生：不被旧分镜 SC007 拦截，不建下一阶段任务
    done = c.post(f"/api/projects/minsu_s/muse-tasks/{tid}/confirm"
                  "?regen_downstream=false").json()
    assert done["status"] == "done", done
    assert not done.get("next_task")
    assert [d["stage"] for d in done["downstream_stale"]] == [
        "assets", "storyboard", "image-prompts", "video-prompts"]
    # 一键重生下游：建视觉设定任务，auto_next 链式推进
    r = c.post("/api/projects/minsu_s/stages/write/regen-downstream").json()
    assert r["suite"] == "muse" and r["next_task"]["stage"] == "assets"
    st = c.get("/api/projects/minsu_s/stage-task/assets").json()
    assert st["task"]["status"] == "pending"


def test_frontend_stale_and_choice_ui():
    root = Path(__file__).resolve().parents[2]
    js = adapter_source()
    assert "一键重生下游" in js and "只确认不重生" in js and "regen_downstream=" in js
    assert "下游已过期需重生" in js
    html = (root / "app" / "web" / "index.html").read_text(encoding="utf-8")
    assert "stage_stale" in html and "●过期" in html
