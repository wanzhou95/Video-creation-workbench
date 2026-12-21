"""商品短剧⑤段视频下载：顺序命名（补零）/批量 zip/清单/无选定版报错。

tmp 项目造小假 mp4，不计费、不碰真实数据。
"""
import io
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient

from app import pd_video
from app.project import Project
from tests.test_product_drama_segments import DOC
from app.tests._adapter_src import adapter_source


def _proj(tmp_path, name="proj"):
    root = tmp_path / "projects" / name
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({
        "title": "测试片", "format": {"aspect_ratio": "9:16"},
        "owner": "nopay",
        "product_drama": {"flow": "drama10", "target_model": "wan3"}},
        ensure_ascii=False), encoding="utf-8")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(DOC, encoding="utf-8")
    return Project(root)


def _add_version(p, index, version=1, select=True):
    out = p.ep_dir("EP001") / "制作成果" / "视频" / f"SEG-{index:02d}_v{version}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(f"fake-mp4-seg{index}-v{version}".encode())
    pd_video.register_segment_version(p, "EP001", index, out, model="mock")
    if select:
        pd_video.select_segment_version(p, "EP001", index, version)
    return out


def test_download_name_zero_padded_sortable():
    seg2 = {"index": 2, "title": "街道 · 开场"}
    seg10 = {"index": 10, "title": "街道 · 产品段"}
    n2 = pd_video.segment_download_name("EP001", seg2, 1, total=68)
    n10 = pd_video.segment_download_name("EP001", seg10, 2, total=68)
    assert n2 == "EP001_段002_街道_开场_v1.mp4"
    assert n10 == "EP001_段010_街道_产品段_v2.mp4"
    assert sorted([n10, n2]) == [n2, n10]  # 按名称排序即播放顺序
    # 总段数更宽时同宽补零
    assert "_段0002_" in pd_video.segment_download_name("EP001", seg2, 1, total=1000)


def test_download_name_sanitizes_illegal_chars():
    seg = {"index": 1, "title": '路口/救人: "雨夜" <特写> | 定格?'}
    name = pd_video.segment_download_name("EP001", seg, 1, total=68)
    assert not any(c in name for c in '<>:"/\\|?*')
    assert name.startswith("EP001_段001_") and name.endswith("_v1.mp4")


def test_segments_status_download_names_and_splice(tmp_path):
    p = _proj(tmp_path)
    _add_version(p, 1)
    st = pd_video.segments_status(p)
    v = st["segments"][0]["versions"][0]
    assert v["download_name"] == "EP001_段001_街道_开场_v1.mp4"
    assert st["download"] == {"selected": [1], "missing": [2]}
    assert st["splice"] is None
    splice = (p.ep_dir("EP001") / "制作成果" / "成片"
              / f"{p.root.name}_EP001_成片.mp4")
    splice.parent.mkdir(parents=True, exist_ok=True)
    splice.write_bytes(b"fake-final")
    st = pd_video.segments_status(p)
    assert st["splice"]["download_name"] == "测试片_EP001_成片.mp4"


def test_build_selected_zip_order_and_manifest(tmp_path):
    p = _proj(tmp_path)
    _add_version(p, 2)
    _add_version(p, 1)
    tmp_zip, zip_name, plan = pd_video.build_selected_zip(p, "EP001")
    try:
        assert zip_name == "测试片_EP001_段视频_选定版.zip"
        assert plan["missing"] == []
        with zipfile.ZipFile(tmp_zip) as zf:
            names = zf.namelist()
            assert names == ["顺序清单.txt",
                             "EP001_段001_街道_开场_v1.mp4",
                             "EP001_段002_街道_产品段_v1.mp4"]
            assert zf.read(names[1]) == b"fake-mp4-seg1-v1"
            manifest = zf.read("顺序清单.txt").decode("utf-8-sig")
        assert "段号" in manifest and "EP001_段002_街道_产品段_v1.mp4" in manifest
    finally:
        tmp_zip.unlink(missing_ok=True)


def test_build_selected_zip_partial_and_none(tmp_path):
    p = _proj(tmp_path)
    with pytest.raises(ValueError, match="还没有选定版"):
        pd_video.build_selected_zip(p, "EP001")
    _add_version(p, 1)
    tmp_zip, _name, plan = pd_video.build_selected_zip(p, "EP001")
    try:
        assert plan["missing"] == [2]
        with zipfile.ZipFile(tmp_zip) as zf:
            manifest = zf.read("顺序清单.txt").decode("utf-8-sig")
            assert "缺选定版段：[2]" in manifest
            assert len(zf.namelist()) == 2
    finally:
        tmp_zip.unlink(missing_ok=True)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("nopay", "nopay-pass-1", "user")
    users.set_paid_enabled("nopay", False)
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    p = _proj(tmp_path, "demo")
    _add_version(p, 1)
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return TestClient(main.app)


def test_download_zip_route_paid_disabled_ok(client):
    # 付费禁用账号可下载（下载不计费，不挂付费闸门）
    assert client.post("/api/login", json={
        "username": "nopay", "password": "nopay-pass-1"}).status_code == 200
    r = client.get("/api/projects/demo/product-drama/segments/download-zip",
                   params={"ep": "EP001"})
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert "EP001_段001_街道_开场_v1.mp4" in zf.namelist()


def test_frontend_bulk_download_wiring():
    adapter = adapter_source()
    assert "downloadSelectedSegs" in adapter
    assert "pdDownloadZip" in adapter and "nodeSegDownloadZip" in adapter
    assert "segments/download-zip" in adapter
    assert "还没有选定版视频" in adapter
    # 单段下载用后端补零 download_name，不再拼未补零段号
    assert "sel.download_name" in adapter and "v.download_name" in adapter
    assert "'_段' + s.index" not in adapter
    assert "'_段' + sg.index" not in adapter
