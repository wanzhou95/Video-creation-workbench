"""场景登记以实景照片为准：解析/未登记计数/回填不洗登记/下游输入带登记。tmp/mock。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient

REG = """# 场景登记（民宿实景）

## REF-SCENE-01 · 三层海景阳台（东向）
- 文件：输入/实景/balcony.jpg
- 地点：三层海景阳台（东向）
- 描述：约 6㎡ 露台，白色矮墙，藤编双人椅靠右
- 锚点：白色矮墙、右侧藤编双人椅、海平线在画面上 1/3
- 衍生：（按需）

## REF-SCENE-02 · 二层 201 大床房（落地窗）
- 文件：输入/实景/room.jpg
- 地点：二层 201 大床房（落地窗）
- 描述：（填：房间大小、床的位置、窗朝向）
- 锚点：（填：3–5 个特征）
- 衍生：（按需）
"""


def _proj(tmp_path, registry=REG, photos=("balcony.jpg", "room.jpg", "beach.jpg")):
    root = tmp_path / "p1"
    (root / "输入" / "实景").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "海景民宿", "creator_authority": {"production_profile":
         {"choices": {"form": "实拍"}}}}), encoding="utf-8")
    if registry is not None:
        (root / "输入" / "场景登记.md").write_text(registry, encoding="utf-8")
    for n in photos:
        (root / "输入" / "实景" / n).write_bytes(b"\xff\xd8fake")
    from app.project import Project
    return Project(root)


def test_parse_and_unregistered(tmp_path):
    from app.project import parse_scene_registry, unregistered_photos
    p = _proj(tmp_path)
    entries = parse_scene_registry(p)
    assert [e["ref"] for e in entries] == ["REF-SCENE-01", "REF-SCENE-02"]
    assert entries[0]["place"] == "三层海景阳台（东向）"
    assert entries[0]["photo_exists"] and not entries[0]["desc_missing"]
    assert entries[1]["desc_missing"] and entries[1]["anchor_missing"]
    assert unregistered_photos(p) == ["beach.jpg"]


def test_empty_registry_no_entries(tmp_path):
    from app.project import parse_scene_registry, scene_registry_brief, unregistered_photos
    p = _proj(tmp_path, registry=None, photos=())
    assert parse_scene_registry(p) == []
    assert unregistered_photos(p) == []
    assert scene_registry_brief(p) == ""


def test_brief_carries_photo_desc_and_missing_warning(tmp_path):
    from app.project import scene_registry_brief
    brief = scene_registry_brief(_proj(tmp_path))
    assert "REF-SCENE-01" in brief and "输入/实景/balcony.jpg" in brief
    assert "藤编双人椅靠右" in brief
    assert "尚未填写" in brief and "不得虚构地点" in brief
    assert "beach.jpg" in brief  # 未登记照片明确排除


def test_sync_never_rebinds_registered_photo(tmp_path):
    """用户登记的照片绑定不能被阶段运行时的回填按文件名排序洗掉。"""
    from app.project import sync_scene_registry
    reg = REG.replace("balcony.jpg", "room.jpg").replace(
        "- 文件：输入/实景/room.jpg\n- 地点：二层", "- 文件：输入/实景/balcony.jpg\n- 地点：二层")
    p = _proj(tmp_path, registry=reg)
    assert sync_scene_registry(p) == []
    text = (p.root / "输入" / "场景登记.md").read_text(encoding="utf-8")
    assert text == reg


def test_sync_fills_only_missing_binding(tmp_path):
    from app.project import sync_scene_registry
    reg = REG.replace("输入/实景/room.jpg", "输入/实景/不存在.jpg")
    p = _proj(tmp_path, registry=reg)
    updates = sync_scene_registry(p)
    assert updates == [("REF-SCENE-02", "输入/实景/beach.jpg")]
    text = (p.root / "输入" / "场景登记.md").read_text(encoding="utf-8")
    assert "输入/实景/balcony.jpg" in text  # 已登记条目不动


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
    assert c.post("/api/login", json={"username": "boss3",
                                      "password": "boss-pass-3"}).status_code == 200
    assert c.post("/api/projects", json={"id": "minsu_s", "title": "海景民宿",
                                         "aspect": "9:16", "target_seconds": 20,
                                         "form": "实拍"}).status_code == 201
    proj = root / "minsu_s"
    (proj / "输入" / "实景").mkdir(parents=True, exist_ok=True)
    (proj / "输入" / "场景登记.md").write_text(REG, encoding="utf-8")
    for n in ("balcony.jpg", "room.jpg", "beach.jpg"):
        (proj / "输入" / "实景" / n).write_bytes(b"\xff\xd8fake")
    (proj / "剧集" / "EP001").mkdir(parents=True, exist_ok=True)
    return c, proj


def test_scenes_endpoint_registered_and_unregistered(env):
    c, _ = env
    data = c.get("/api/projects/minsu_s/scenes").json()
    assert [e["ref"] for e in data["registered"]] == ["REF-SCENE-01", "REF-SCENE-02"]
    assert data["registered"][0]["url"].endswith("balcony.jpg?category=%E5%AE%9E%E6%99%AF")
    assert data["registered"][1]["desc_missing"] is True
    assert [a["name"] for a in data["unregistered"]] == ["beach.jpg"]


def test_write_stage_muse_task_inputs_and_references(env):
    c, _ = env
    c.put("/api/projects/minsu_s/nodes/suite", json={"suite": "muse"})
    task = c.post("/api/projects/minsu_s/run/write").json()["muse_task"]
    assert any(i["path"] == "输入/场景登记.md" for i in task["inputs"])
    refs = {(r["ref"], r["path"]) for r in task["references"]}
    assert ("REF-SCENE-01", "输入/实景/balcony.jpg") in refs
    assert "三层海景阳台（东向）" in task["prompt"]
    assert "不得虚构地点" in task["prompt"]


def test_engine_messages_include_scene_brief(env):
    _, proj = env
    from app.engine import build_messages
    from app.project import Project, scene_registry_brief
    from app.skills import STAGES
    msgs = build_messages(STAGES["write"], "卖点简报", "- 输入/场景登记.md",
                          marketing=True,
                          scene_brief=scene_registry_brief(Project(proj)))
    assert "REF-SCENE-01" in msgs[1]["content"]
    assert "输入/实景/balcony.jpg" in msgs[1]["content"]
