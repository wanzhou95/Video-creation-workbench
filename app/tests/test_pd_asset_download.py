"""商品短剧④设定图下载：单张带显示文件名/批量 zip 同名+清单/缺图不打包/
无已就绪报错/账号隔离（他人项目拒绝，admin 可下）/前端接线。

tmp 项目造小假图，不计费、不碰真实数据。
"""
import io
import json
import sys
import zipfile
from pathlib import Path
from urllib.parse import quote, unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient

from app import product_drama as pd
from app.project import Project
from tests.test_product_drama_segments import DOC

READY = ["s1_街道.jpg", "01_小林.jpg"]   # DOC 清单中两张就绪
MISSING = "_ref_product.png"             # DOC 清单中缺图


def _proj(tmp_path, name="demo", owner="nopay", ready=True):
    root = tmp_path / "projects" / name
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({
        "title": "测试片", "format": {"aspect_ratio": "9:16"},
        "owner": owner,
        "product_drama": {"flow": "drama10", "target_model": "wan3"}},
        ensure_ascii=False), encoding="utf-8")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(DOC, encoding="utf-8")
    if ready:
        home = root / "剧集" / "EP001" / "设定图"
        home.mkdir(parents=True)
        for f in READY:
            (home / f).write_bytes(f"fake-img-{f}".encode())
    return Project(root)


def test_build_assets_zip_display_names_and_manifest(tmp_path):
    p = _proj(tmp_path)
    tmp_zip, zip_name, plan = pd.build_assets_zip(p, "EP001")
    try:
        assert zip_name == "测试片_EP001_设定图.zip"
        assert sorted(plan["items"]) == sorted(READY)
        assert plan["missing"] == [MISSING]
        with zipfile.ZipFile(tmp_zip) as zf:
            names = zf.namelist()
            assert names[0] == "清单.txt"
            assert sorted(names[1:]) == sorted(READY)  # zip 内=卡片显示名
            assert zf.read("01_小林.jpg") == "fake-img-01_小林.jpg".encode()
            manifest = zf.read("清单.txt").decode("utf-8-sig")
        assert "01_小林.jpg" in manifest and MISSING in manifest
        assert "缺图未打包" in manifest
    finally:
        tmp_zip.unlink(missing_ok=True)


def test_build_assets_zip_none_ready_raises(tmp_path):
    p = _proj(tmp_path, ready=False)
    with pytest.raises(ValueError, match="还没有已就绪设定图"):
        pd.build_assets_zip(p, "EP001")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("nopay", "nopay-pass-1", "user")
    users.set_paid_enabled("nopay", False)
    users.create_user("other", "other-pass-1", "user")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
    _proj(tmp_path, "demo", owner="nopay")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return TestClient(main.app)


def _login(client, u, pw):
    assert client.post("/api/login", json={
        "username": u, "password": pw}).status_code == 200


def test_single_download_keeps_display_name(client):
    # 付费禁用账号可下载（不计费）；Content-Disposition 带显示文件名
    _login(client, "nopay", "nopay-pass-1")
    path = "剧集/EP001/设定图/01_小林.jpg"
    r = client.get("/api/projects/demo/nodes/asset/file", params={
        "path": path, "download": 1, "dl_name": "01_小林.jpg"})
    assert r.status_code == 200
    assert r.content == "fake-img-01_小林.jpg".encode()
    disp = unquote(r.headers["content-disposition"])
    assert "attachment" in disp and "01_小林.jpg" in disp


def test_assets_zip_route_and_isolation(client):
    _login(client, "nopay", "nopay-pass-1")
    r = client.get("/api/projects/demo/product-drama/assets/download-zip",
                   params={"ep": "EP001"})
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert sorted(zf.namelist()[1:]) == sorted(READY)
    # 他人账号：zip 与单图都拒绝（404 防枚举）
    _login(client, "other", "other-pass-1")
    assert client.get(
        "/api/projects/demo/product-drama/assets/download-zip").status_code == 404
    assert client.get("/api/projects/demo/nodes/asset/file", params={
        "path": "剧集/EP001/设定图/01_小林.jpg", "download": 1,
        "dl_name": "01_小林.jpg"}).status_code == 404
    # admin 可下全部
    _login(client, "boss", "boss-pass-1")
    assert client.get(
        "/api/projects/demo/product-drama/assets/download-zip").status_code == 200


def test_frontend_download_wiring():
    adapter = (Path(__file__).resolve().parent.parent
               / "web" / "adapter.js").read_text(encoding="utf-8")
    # 单张：仅已就绪渲染，dl_name=卡片显示文件名
    assert "pdAssetDownloadBtn" in adapter
    assert "a.exists && a.path" in adapter
    assert "dl_name=' + encodeURIComponent(a.file)" in adapter
    assert adapter.count("pdAssetDownloadBtn(a)") == 2  # 更多菜单 helper+增量更新器（工作室/节点共用）
    # 批量：顶部按钮，无已就绪禁用明示
    assert "pdAssetsDownloadZipBtn" in adapter
    assert "assets/download-zip" in adapter
    assert "批量下载已就绪图" in adapter
    assert "还没有已就绪设定图：先生成或上传设定图，再批量下载" in adapter
    assert adapter.count("pdAssetsDownloadZipBtn(d, ep)") == 2
