"""通用保存验项目身份：串账号/串文档/flow 不匹配/骤变拦截不落盘，
正常保存先备份。tmp 项目，零费用。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient

BIG_SCRIPT = "# 剧本\n" + "".join(
    f"## 第{i}场\n" + "台词内容填充。" * 40 + "\n" for i in range(1, 9))
SEG_DOC = "# 视频提示词\n## 段1（5秒）\n画面一\n## 段2（5秒）\n画面二\n"
SHOT_DOC = "## SHOT-EP001-01 · 客厅\n- 时长：5 秒\n## SHOT-EP001-02 · 厨房\n- 时长：5 秒\n"


def _mkproj(root, pid, owner="", flow=""):
    d = root / pid
    (d / "剧集" / "EP001").mkdir(parents=True)
    cfg = {"title": pid}
    if owner:
        cfg["owner"] = owner
    if flow == "drama10":
        cfg["product_drama"] = {"flow": "drama10"}
    if flow == "manju10":
        cfg["manju_drama"] = {"flow": "manju10"}
    (d / "short-drama.json").write_text(json.dumps(cfg), encoding="utf-8")
    (d / "剧集" / "EP001" / "剧本.md").write_text(BIG_SCRIPT, encoding="utf-8")
    return d


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass", "user")
    users.create_user("bob", "bob-pass", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    _mkproj(root, "alice_drama", "alice", "drama10")
    _mkproj(root, "bob_proj", "bob")
    _mkproj(root, "alice_manju", "alice", "manju10")
    monkeypatch.setattr(settings, "projects_root", root)
    c = TestClient(main.app)
    c.post("/api/login", json={"username": "alice", "password": "alice-pass"})
    c.root = root
    return c


def _put(c, pid, name, content, ep="EP001"):
    return c.put(f"/api/projects/{pid}/docs/{name}",
                 params={"ep": ep}, json={"content": content})


def test_cross_account_write_404_not_saved(client):
    before = (client.root / "bob_proj/剧集/EP001/剧本.md").read_text(encoding="utf-8")
    r = _put(client, "bob_proj", "剧本.md", "# 串写\n")
    assert r.status_code == 404
    assert (client.root / "bob_proj/剧集/EP001/剧本.md").read_text(
        encoding="utf-8") == before


def test_shrink_and_empty_blocked_not_saved(client):
    f = client.root / "alice_drama/剧集/EP001/剧本.md"
    for bad in ("只有碎片", ""):
        r = _put(client, "alice_drama", "剧本.md", bad)
        assert r.status_code == 400, r.text
        assert "保存已拦截" in r.json()["detail"]
        assert f.read_text(encoding="utf-8") == BIG_SCRIPT


def test_cross_doc_signature_blocked(client):
    f = client.root / "alice_drama/剧集/EP001/剧本.md"
    for bad in (SEG_DOC, SHOT_DOC):
        r = _put(client, "alice_drama", "剧本.md", bad)
        assert r.status_code == 400 and "串文档" in r.json()["detail"]
        assert f.read_text(encoding="utf-8") == BIG_SCRIPT


def test_flow_mismatch_blocked(client):
    r = _put(client, "alice_manju", "卖点", "卖点内容")
    assert r.status_code == 400 and "不属于漫剧新流程" in r.json()["detail"]
    assert not (client.root / "alice_manju/输入/卖点.md").exists()
    r = _put(client, "alice_drama", "原著", "原著内容")
    assert r.status_code == 400 and "不属于商品短剧" in r.json()["detail"]


def test_bad_episode_blocked(client):
    r = _put(client, "alice_drama", "剧本.md", BIG_SCRIPT, ep="../EP002")
    assert r.status_code == 400 and "集号" in r.json()["detail"]


def test_normal_save_backs_up_old(client):
    new = BIG_SCRIPT.replace("台词内容填充", "新台词填充啊")
    r = _put(client, "alice_drama", "剧本.md", new)
    assert r.status_code == 200, r.text
    assert r.json()["backup"].endswith("剧本_v1.md")
    hist = client.root / "alice_drama/剧集/EP001/历史/剧本_v1.md"
    assert hist.read_text(encoding="utf-8") == BIG_SCRIPT
    assert (client.root / "alice_drama/剧集/EP001/剧本.md").read_text(
        encoding="utf-8") == new


def test_nodes_save_text_guard_and_backup(tmp_path):
    from app import nodes
    from app.project import Project
    d = _mkproj(tmp_path, "p1", "alice", "drama10")
    p = Project(d)
    with pytest.raises(nodes.NodeError, match="保存已拦截"):
        nodes.save_text(p, "EP001", "剧本.md", "碎片")
    assert (d / "剧集/EP001/剧本.md").read_text(encoding="utf-8") == BIG_SCRIPT
    # ③经节点保存同样走段数闸门
    from tests.test_product_drama_segments import DOC as SEG_REAL
    (d / "剧集/EP001/视频提示词.md").write_text(SEG_REAL, encoding="utf-8")
    with pytest.raises(nodes.NodeError, match="③现行 2 段"):
        nodes.save_text(p, "EP001", "视频提示词.md", "无段头碎片")
    out = nodes.save_text(p, "EP001", "剧本.md",
                          BIG_SCRIPT.replace("台词内容填充", "新台词填充啊"))
    assert out["backup"].endswith("剧本_v1.md")
