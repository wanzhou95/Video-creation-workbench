"""素材库批量上传回归：同名/词干自动关联④、保留原名、重名改名、逐个失败、
聚合可见（④素材库弹窗/节点素材库同源）、账号隔离。tmp，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app import nodes
from app.project import Project


def _proj(tmp_path):
    root = tmp_path / "demo"
    root.mkdir(parents=True)
    (root / "short-drama.json").write_text(
        json.dumps({"title": "demo"}), encoding="utf-8")
    return Project(root)


def test_upload_keeps_name_renames_dup_and_lists(tmp_path):
    p = _proj(tmp_path)
    out = nodes.upload_materials(p, [
        ("医院窗口.jpg", b"img1"), ("医院窗口.jpg", b"img2"),
        ("片段.mp4", b"vid"), ("配音.mp3", b"aud"),
        ("说明.txt", b"text"), ("空图.png", b""),
        ("../穿越.png", b"safe")])
    # 只收图片：mp4/mp3/txt/空文件都失败并明示，图片原名保留/重名改名
    assert out["saved_count"] == 3 and out["failed_count"] == 4
    names = [s["name"] for s in out["saved"]]
    assert names == ["医院窗口.jpg", "医院窗口_2.jpg",
                     "穿越.png"]  # 原名保留/重名改名/去路径
    assert not (p.root / "素材库" / "片段.mp4").exists()
    assert not (p.root / "素材库" / "配音.mp3").exists()
    assert (p.root / "素材库" / "医院窗口.jpg").read_bytes() == b"img1"
    assert (p.root / "素材库" / "医院窗口_2.jpg").read_bytes() == b"img2"
    assert not (tmp_path / "穿越.png").exists()
    fails = {f["name"]: f["error"] for f in out["failed"]}
    assert "只收图片" in fails["说明.txt"] and "为空" in fails["空图.png"]
    assert "只收图片" in fails["片段.mp4"] and "只收图片" in fails["配音.mp3"]
    # 聚合可见：origin=upload，④选图/浏览与节点素材库同源
    mats = nodes.list_materials(p)
    ups = [m for m in mats if m["origin"] == "upload"]
    assert {m["path"] for m in ups} == {s["path"] for s in out["saved"]}
    assert {m["kind"] for m in ups} == {"image"}


def test_upload_limits(tmp_path, monkeypatch):
    p = _proj(tmp_path)
    monkeypatch.setitem(nodes.MATERIAL_UPLOAD_LIMITS, "image", 3)
    out = nodes.upload_materials(p, [("大图.png", b"1234"), ("小图.png", b"12")])
    assert out["saved_count"] == 1 and out["failed_count"] == 1
    assert "上限" in out["failed"][0]["error"]
    with pytest.raises(nodes.NodeError):
        nodes.upload_materials(p, [])
    with pytest.raises(nodes.NodeError):
        nodes.upload_materials(
            p, [("a.png", b"x")] * (nodes.MATERIAL_UPLOAD_MAX_FILES + 1))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, users
    from app.config import settings
    users.create_user("alice", "alice-pass", "user")
    users.create_user("bob", "bob-pass", "user")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    for pid, owner in (("alice_proj", "alice"), ("bob_proj", "bob")):
        d = root / pid
        d.mkdir(parents=True)
        (d / "short-drama.json").write_text(
            json.dumps({"title": pid, "owner": owner}), encoding="utf-8")
    monkeypatch.setattr(settings, "projects_root", root)
    return TestClient(main.app)


def test_upload_api_and_isolation(client, tmp_path):
    client.post("/api/login", json={"username": "alice",
                                    "password": "alice-pass"})
    r = client.post("/api/projects/alice_proj/materials/upload", files=[
        ("files", ("a.jpg", b"img", "image/jpeg")),
        ("files", ("b.txt", b"x", "text/plain"))])
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["saved_count"] == 1 and body["failed_count"] == 1
    mats = client.get("/api/projects/alice_proj/materials").json()["materials"]
    assert any(m["path"] == "素材库/a.jpg" and m["origin"] == "upload"
               for m in mats)
    # 他人项目上传 404，不落盘
    r = client.post("/api/projects/bob_proj/materials/upload", files=[
        ("files", ("evil.jpg", b"x", "image/jpeg"))])
    assert r.status_code == 404
    assert not (tmp_path / "projects" / "bob_proj" / "素材库").exists()


def test_frontend_upload_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web"
               / "adapter.js").read_text(encoding="utf-8")
    for token in ("uploadMaterialsBatch", "matUploadBtnHtml('pdMatUpload')",
                  "matUploadBtnHtml('pdLibUpload')",
                  "matUploadBtnHtml('nodeMatUpload')",
                  "/materials/upload", "批量上传中", "批量上传完成",
                  "素材库上传", "自动关联④"):
        assert token in adapter, token
    # 空库也打开选图弹窗（空状态可批量上传），不再提前 return
    assert "素材库里还没有图片，先生成或上传素材" not in adapter
    # 素材库只显示图片：上传 accept 只图片、无视频/音频类型筛选
    assert "MAT_UPLOAD_ACCEPT = '.png,.jpg,.jpeg,.webp'" in adapter
    assert "pdMatFilter" not in adapter
    assert "kindLabel = { image: '图片' }" in adapter
    assert adapter.count("m.kind === 'image' && m.path") >= 3
