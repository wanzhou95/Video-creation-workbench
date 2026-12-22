"""漫剧第二季关联：继承复制/独立演进/季数/隔离/删除明示。零费用。

覆盖：新建关联继承清单计数（人物人/设定图张/文档份）、原项目
文件哈希不变、新项目原文空起步默认不带剧本、改人物表不回写、
季数递增（第二季再关联=第三季）、同一原项目多个第二季、
不存在/非 manju10/他人项目/admin 跨账号明确报错不建半成品、
继承失败回滚、删除原项目明示关联季且不影响已继承资产、
删第二季不影响原项目、普通新建回归、前端选择/标签/删除明示。
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source

ADAPTER = adapter_source()

TABLE = (
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 林小满 | 26岁 | 林家二女儿，县城服装厂质检员 | "
    "洗得发白的藏青工装外套配灰色直筒裤，黑布鞋，高马尾，左手腕红绳 | "
    "嘴硬心软；推动每场对质 |\n"
    "| 陈大山 | 40岁 | 服装厂厂长，林小满的舅舅 | "
    "灰色夹克配黑西裤，皮鞋，短发微秃，腰间钥匙串 | 圆滑怕事 |\n")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass-1", "user")
    users.create_user("bob", "bob-pass-1", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE",
                        tmp_path / "sessions.json")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return TestClient(main.app)


def _login(client, name):
    r = client.post("/api/login", json={"username": name,
                                        "password": f"{name}-pass-1"})
    assert r.status_code == 200, r.text


def _create(client, pid, title, form="漫剧新流程", inherit=""):
    body = {"id": pid, "title": title, "aspect": "16:9",
            "target_seconds": None, "form": form, "note": ""}
    if inherit:
        body["inherit_from_project_id"] = inherit
    return client.post("/api/projects", json=body)


def _seed_source(client):
    """alice 的第一季：人物表/设定图/画风/世界观/原文/费用文件。"""
    from app.config import settings
    assert _create(client, "manju_s1", "林家小院").status_code == 201
    root = settings.projects_root / "manju_s1"
    (root / "人物表.md").write_text(
        "# 人物表（全剧共享，跨集复用）\n\n" + TABLE, encoding="utf-8")
    home = root / "设定图"
    home.mkdir(exist_ok=True)
    (home / "CHAR-林小满.png").write_bytes(b"fake-png-lin")
    (home / "SCENE-服装厂.jpg").write_bytes(b"fake-jpg-scene")
    (home / "PROP-红绳.png").write_bytes(b"fake-png-prop")
    (home / "人物差异化提示词.json").write_text(
        '{"林小满": "same face"}', encoding="utf-8")
    (home / "历史").mkdir(exist_ok=True)
    (home / "历史" / "旧图.png").write_bytes(b"old")
    (root / "世界观设定.md").write_text(
        "# 世界观\n\n县城服装厂，九十年代。\n", encoding="utf-8")
    (root / "输入").mkdir(exist_ok=True)
    (root / "输入" / "原著.md").write_text(
        "第一章\n**林小满**：第一季原文台词。\n", encoding="utf-8")
    (root / "费用账本.json").write_text('{"total": 9}', encoding="utf-8")
    cfg = json.loads((root / "short-drama.json").read_text(encoding="utf-8"))
    cfg.update({"style_id": "guoman3d", "style_name": "国漫3D半写实仿真人",
                "style_prompt": "3D guoman", "style_negative": "2D",
                "style_source": "preset"})
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return root


def _hashes(root: Path) -> dict:
    return {f.relative_to(root).as_posix():
            hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(root.rglob("*")) if f.is_file()}


def test_inherit_counts_source_untouched_and_independent(client):
    from app.config import settings
    from app.pd_common import resolve_asset_path, shared_asset_home
    _login(client, "alice")
    src = _seed_source(client)
    before = _hashes(src)

    # 来源选项：名称（ID）+季数
    items = client.get("/api/manju/season-sources").json()["items"]
    assert items == [{"id": "manju_s1", "title": "林家小院", "season": 1,
                      "label": "林家小院（manju_s1）·第1季",
                      "season_label": ""}]

    r = _create(client, "manju_s2", "林家小院第二季", inherit="manju_s1")
    assert r.status_code == 201, r.text
    meta = r.json()
    assert meta["season_label"] == "第2季·关联自 林家小院（manju_s1）"
    mj = meta["manju_drama"]
    assert mj["season"] == 2 and mj["selected_episodes"] == []
    ss = mj["season_source"]
    assert ss["project_id"] == "manju_s1" and ss["title"] == "林家小院"
    assert ss["season"] == 1 and ss["inherited_at"]
    assert (ss["character_count"], ss["character_unit"]) == (2, "人")
    assert (ss["image_count"], ss["image_unit"]) == (3, "张")
    assert (ss["doc_count"], ss["doc_unit"]) == (1, "份")
    assert ss["style_name"] == "国漫3D半写实仿真人"
    assert "默认不带剧本" in ss["note"]

    dst = settings.projects_root / "manju_s2"
    # 继承副本：文件名不变、内容一致、标注来源；历史旧图不带
    assert (dst / "设定图" / "CHAR-林小满.png").read_bytes() == b"fake-png-lin"
    assert (dst / "设定图" / "人物差异化提示词.json").exists()
    assert not (dst / "设定图" / "历史" / "旧图.png").exists()
    char = (dst / "人物表.md").read_text(encoding="utf-8")
    assert "继承自 林家小院（manju_s1）" in char and "林小满" in char
    world = (dst / "世界观设定.md").read_text(encoding="utf-8")
    assert "继承自" in world and "九十年代" in world
    cfg = json.loads((dst / "short-drama.json").read_text(encoding="utf-8"))
    assert cfg["style_id"] == "guoman3d" and cfg["owner"] == "alice"
    # 独立：原文窗口空起步、无分集规划、无费用账本带入
    assert not (dst / "输入" / "原著.md").exists()
    assert not (dst / "输入" / "分集规划.json").exists()
    assert not (dst / "费用账本.json").exists()
    payload = client.get("/api/projects/manju_s2/manju/source").json()
    assert payload["source_exists"] is False
    assert payload["source_versions"] == [] and payload["plan"] is None
    assert payload["season_label"] == "第2季·关联自 林家小院（manju_s1）"
    assert payload["season_source"]["image_count"] == 3
    # 同脸参考挂继承设定图（⑤按文件名挂载同口径）
    assert resolve_asset_path(shared_asset_home(dst),
                              "CHAR-林小满.png").is_file()
    # 原项目文件哈希不变
    assert _hashes(src) == before

    # 独立演进：新季改人物表新增造型，不回写原项目
    new_table = TABLE + ("| 林小满 | 27岁 | 林家二女儿，夜校毕业 | "
                         "红色呢子大衣配黑长裤，低马尾，左手腕红绳 | "
                         "嘴硬心软 |\n")
    r = client.put("/api/projects/manju_s2/manju/character-table",
                   json={"text": new_table})
    assert r.status_code == 200, r.text
    assert "红色呢子大衣" in (dst / "人物表.md").read_text(encoding="utf-8")
    assert _hashes(src) == before

    # 列表卡片季数标签
    listed = {p["id"]: p for p in client.get("/api/projects").json()}
    assert listed["manju_s2"]["season_label"] == \
        "第2季·关联自 林家小院（manju_s1）"
    assert listed["manju_s1"]["season_label"] == ""


def test_season_increments_and_multiple_children(client):
    _login(client, "alice")
    _seed_source(client)
    assert _create(client, "manju_s2a", "第二季甲",
                   inherit="manju_s1").status_code == 201
    r = _create(client, "manju_s2b", "第二季乙", inherit="manju_s1")
    assert r.status_code == 201, r.text
    assert r.json()["manju_drama"]["season"] == 2
    # 第二季再关联 = 第三季
    r = _create(client, "manju_s3", "第三季", inherit="manju_s2a")
    assert r.status_code == 201, r.text
    assert r.json()["season_label"] == "第3季·关联自 第二季甲（manju_s2a）"
    links = client.get(
        "/api/projects/manju_s1/manju/season-links").json()
    assert [c["id"] for c in links["linked_seasons"]] == \
        ["manju_s2a", "manju_s2b"]
    assert "2 个关联季项目" in links["delete_impact"]
    assert "不影响已继承资产" in links["delete_impact"]


def test_illegal_sources_and_isolation(client):
    from app.config import settings
    _login(client, "alice")
    _seed_source(client)
    assert _create(client, "prod_1", "商品", form="商品短剧").status_code == 201
    # 不存在 / 非 manju10 / 非漫剧 form 关联：明确报错不建半成品
    for pid, form, inherit, needle in (
            ("bad_1", "漫剧新流程", "no_such", "不存在"),
            ("bad_2", "漫剧新流程", "prod_1", "不是漫剧新流程"),
            ("bad_3", "商品短剧", "manju_s1", "只适用于漫剧")):
        r = _create(client, pid, "坏", form=form, inherit=inherit)
        assert r.status_code == 400 and needle in r.json()["detail"], r.text
        assert not (settings.projects_root / pid).exists()
    # 他人项目：bob 不能继承 alice 的，来源列表也不列
    client.post("/api/logout")
    _login(client, "bob")
    assert client.get("/api/manju/season-sources").json()["items"] == []
    r = _create(client, "bob_s2", "偷季", inherit="manju_s1")
    assert r.status_code == 400 and "不是当前账号自己" in r.json()["detail"]
    assert not (settings.projects_root / "bob_s2").exists()
    # admin 不跨账号继承；但可继承自己的
    client.post("/api/logout")
    _login(client, "boss")
    ids = [x["id"] for x in
           client.get("/api/manju/season-sources").json()["items"]]
    assert "manju_s1" not in ids
    r = _create(client, "boss_s2", "跨账号", inherit="manju_s1")
    assert r.status_code == 400 and "管理员也不跨账号" in r.json()["detail"]
    assert not (settings.projects_root / "boss_s2").exists()
    assert _create(client, "boss_s1", "管理员剧").status_code == 201
    r = _create(client, "boss_s2", "管理员第二季", inherit="boss_s1")
    assert r.status_code == 201 and r.json()["manju_drama"]["season"] == 2


def test_inherit_failure_rolls_back(client, monkeypatch):
    from app import manju_season
    from app.config import settings
    _login(client, "alice")
    _seed_source(client)

    def boom(src, dst):
        raise manju_season.SeasonError("继承资产失败：模拟磁盘错误；已回滚")
    monkeypatch.setattr(manju_season, "inherit", boom)
    r = _create(client, "manju_fail", "失败季", inherit="manju_s1")
    assert r.status_code == 400 and "回滚" in r.json()["detail"]
    assert not (settings.projects_root / "manju_fail").exists()
    assert "manju_fail" not in [p["id"] for p in
                                client.get("/api/projects").json()]


def test_delete_source_impact_and_child_survives(client):
    from app.config import settings
    _login(client, "alice")
    _seed_source(client)
    assert _create(client, "manju_s2", "第二季",
                   inherit="manju_s1").status_code == 201
    # 删除前明示：关联季清单 + 影响
    links = client.get(
        "/api/projects/manju_s1/manju/season-links").json()
    assert links["linked_seasons"][0]["id"] == "manju_s2"
    assert "第2季 第二季（manju_s2）" in links["delete_impact"]
    assert "删除原项目不影响已继承资产" in links["delete_impact"]
    # 确认 ID 不对不删
    r = client.post("/api/projects/manju_s1/delete",
                    json={"confirm_id": "wrong"})
    assert r.status_code == 400
    assert (settings.projects_root / "manju_s1").exists()
    r = client.post("/api/projects/manju_s1/delete",
                    json={"confirm_id": "manju_s1"})
    assert r.status_code == 200, r.text
    assert r.json()["linked_seasons"][0]["id"] == "manju_s2"
    assert "不影响已继承资产" in r.json()["delete_impact"]
    # 已继承资产独立存活，第二季仍可打开
    dst = settings.projects_root / "manju_s2"
    assert (dst / "设定图" / "CHAR-林小满.png").is_file()
    assert (dst / "人物表.md").is_file()
    assert client.get("/api/projects/manju_s2/manju/source").status_code == 200


def test_delete_child_keeps_source_and_plain_create_regression(client):
    from app.config import settings
    _login(client, "alice")
    src = _seed_source(client)
    before = _hashes(src)
    assert _create(client, "manju_s2", "第二季",
                   inherit="manju_s1").status_code == 201
    r = client.post("/api/projects/manju_s2/delete",
                    json={"confirm_id": "manju_s2"})
    assert r.status_code == 200 and r.json()["linked_seasons"] == []
    assert _hashes(src) == before
    # 普通新建零变化：无季数/来源/人物表
    r = _create(client, "manju_plain", "普通漫剧")
    assert r.status_code == 201, r.text
    assert r.json()["season_label"] == ""
    assert "season_source" not in r.json()["manju_drama"]
    assert not (settings.projects_root / "manju_plain" / "人物表.md").exists()
    assert not (settings.projects_root / "manju_plain" / "设定图").exists()


def test_frontend_season_ui():
    # 新建选择（仅漫剧、名称（ID）+季数、默认不带剧本明示）
    assert 'id="pfInherit"' in ADAPTER
    assert "关联原项目（第二季，可选；仅自己的漫剧项目）" in ADAPTER
    assert "/api/manju/season-sources" in ADAPTER
    assert "inherit_from_project_id" in ADAPTER
    assert "原文版本窗口空起步，默认不带剧本" in ADAPTER
    assert "不选就是普通新建" in ADAPTER
    # 列表/卡片标签 + 删除明示
    assert "function _seasonLabel(p)" in ADAPTER
    assert "_seasonTag(p)" in ADAPTER
    assert "/manju/season-links" in ADAPTER
    assert "删除原项目不影响已继承资产" in ADAPTER
    # ①横幅继承清单计数
    assert "data.season_label" in ADAPTER
    assert "已继承复制：人物表" in ADAPTER
    assert "本季原文版本窗口空起步，默认不带剧本" in ADAPTER
