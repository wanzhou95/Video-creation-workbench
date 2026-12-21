"""①②上传剧本文档（2026-12-16 用户点选，与③上传同口径）：预览统计、
确认导入写回原剧本.md/剧本.md、旧版备份历史、下游 mtime 标过期、
空文件拒绝、GBK、付费禁用可上传、导入后②/③生成前置校验通过、
前端工作室①②+节点文本入口接线。全部 tmp mock，不计费。"""
import os
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"

SCRIPT = ("# 《测试原剧本》\n\n## 第1场｜街道 · 开场\n\n小林：你好。\n\n"
          "## 第2场｜店里 · 转折\n\n老板：欢迎光临，这段台词足够长。\n")
IMPLANT = ("# 《测试植入版剧本》\n\n## 第1场｜街道 · 开场\n\n小林：你好。\n\n"
           "## 第2场｜店里 · 产品出场\n\n老板：试试这款纸巾，吸水性强。\n")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss",
                                      "password": "boss-pass-1"}).status_code == 200
    r = c.post("/api/projects", json={"id": "up_drama", "title": "上传剧本测试",
                                     "aspect": "9:16", "target_seconds": 600,
                                     "form": "商品短剧"})
    assert r.status_code == 201, r.text
    return c, tmp_path


def _ep(tmp):
    return tmp / "projects" / "up_drama" / "剧集" / "EP001"


def _upload(c, stage, name, data, preview=False, **params):
    kind = "preview-upload" if preview else "upload"
    return c.post(f"/api/projects/up_drama/product-drama/docs/{stage}/{kind}",
                  params=params,
                  files={"file": (name, data, "text/markdown")})


def test_step1_preview_import_backup_and_downstream_stale(env):
    c, tmp = env
    ep = _ep(tmp)
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "原剧本.md").write_text("# 旧原剧本\n旧内容足够长的一段。\n", encoding="utf-8")
    # 下游已有产物（mtime 设旧）：导入新原剧本后应标过期不删除
    old = time.time() - 3600
    for name in ("剧本.md", "视频提示词.md"):
        (ep / name).write_text("# 下游旧产物\n内容足够长的一段文字。\n", encoding="utf-8")
        os.utime(ep / name, (old, old))
    r = _upload(c, "script-source", "我的原剧本.txt", SCRIPT.encode("utf-8"),
                preview=True)
    assert r.status_code == 200, r.text
    pv = r.json()
    assert pv["can_import"] is True and pv["save_as"] == "原剧本.md"
    assert pv["scene_count"] == 2 and pv["char_count"] > 30
    assert pv["paragraph_count"] >= 3 and pv["existing"] is True
    assert "旧原剧本" in (ep / "原剧本.md").read_text(encoding="utf-8")  # 预览不落盘
    r = _upload(c, "script-source", "我的原剧本.txt", SCRIPT.encode("utf-8"),
                expected_mtime=pv["existing_mtime"])
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["ok"] is True and out["backup"].endswith("历史/原剧本_v1.md")
    assert (ep / "原剧本.md").read_text(encoding="utf-8") == SCRIPT
    assert "旧内容" in (ep / "历史" / "原剧本_v1.md").read_text(encoding="utf-8")
    assert (ep / "剧本.md").exists() and (ep / "视频提示词.md").exists()  # 不删除
    from app import main, web_common
    from app import nodes as node_layer
    stale = node_layer.stage_stale_map(main._project("up_drama"), "EP001")
    assert stale["product-implant"]["stale"] is True
    assert stale["segment-prompts"]["stale"] is True
    # 导入后②生成前置校验认这份上传剧本（补产品名后通过）
    # 已越过原剧本校验，只剩产品信息未填
    assert "产品信息" in (main._stage_prereq_error(
        main._project("up_drama"), "EP001", "product-implant") or "")
    r = c.put("/api/projects/up_drama/product-drama/settings",
              json={"product": {"name": "测试纸巾", "price": "10包9.9",
                                "selling_points": "吸水性强"}})
    assert r.status_code == 200, r.text
    assert main._stage_prereq_error(
        main._project("up_drama"), "EP001", "product-implant") is None


def test_step2_import_backup_stale_and_prereq(env):
    c, tmp = env
    ep = _ep(tmp)
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "剧本.md").write_text("# 旧植入版\n旧内容足够长的一段。\n", encoding="utf-8")
    old = time.time() - 3600
    (ep / "视频提示词.md").write_text("# 旧段提示词\n内容足够长。\n", encoding="utf-8")
    os.utime(ep / "视频提示词.md", (old, old))
    pv = _upload(c, "product-implant", "剧本.md", IMPLANT.encode("gbk"),
                 preview=True).json()
    assert pv["save_as"] == "剧本.md" and pv["encoding"] == "GBK"
    assert pv["scene_count"] == 2
    r = _upload(c, "product-implant", "剧本.md", IMPLANT.encode("gbk"),
                expected_mtime=pv["existing_mtime"])
    assert r.status_code == 201, r.text
    assert r.json()["backup"].endswith("历史/剧本_v1.md")
    assert (ep / "剧本.md").read_text(encoding="utf-8") == IMPLANT
    from app import main, web_common
    from app import nodes as node_layer
    stale = node_layer.stage_stale_map(main._project("up_drama"), "EP001")
    assert stale["segment-prompts"]["stale"] is True
    # 导入后③生成前置校验通过
    assert main._stage_prereq_error(
        main._project("up_drama"), "EP001", "segment-prompts") is None


def test_empty_and_bad_stage_rejected_without_overwrite(env):
    c, tmp = env
    ep = _ep(tmp)
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "原剧本.md").write_text(SCRIPT, encoding="utf-8")
    for data in (b"", "   \n\n  ".encode("utf-8")):
        r = _upload(c, "script-source", "原剧本.md", data)
        assert r.status_code == 400, r.text
        assert "空" in r.json()["detail"]
    assert (ep / "原剧本.md").read_text(encoding="utf-8") == SCRIPT
    assert not (ep / "历史").exists()
    r = _upload(c, "segment-prompts", "x.md", SCRIPT.encode("utf-8"))
    assert r.status_code == 400 and "不支持" in r.json()["detail"]
    r = _upload(c, "script-source", "原剧本.docx", SCRIPT.encode("utf-8"))
    assert r.status_code == 400 and ".md" in r.json()["detail"]


def test_paid_disabled_user_can_upload(env):
    c, tmp = env
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": "alice",
                                      "password": "alice-pass"}).status_code == 200
    r = c.post("/api/projects", json={"id": "alice_drama", "title": "alice短剧",
                                     "aspect": "9:16", "target_seconds": 600,
                                     "form": "商品短剧"})
    assert r.status_code == 201, r.text
    c.post("/api/logout")
    c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"})
    assert c.put("/api/admin/users/alice/paid",
                 json={"paid_enabled": False}).status_code == 200
    c.post("/api/logout")
    c.post("/api/login", json={"username": "alice", "password": "alice-pass"})
    r = c.post("/api/projects/alice_drama/product-drama/docs/script-source/upload",
               files={"file": ("原剧本.md", SCRIPT.encode("utf-8"),
                               "text/markdown")})
    assert r.status_code == 201, r.text
    assert r.json()["save_as"] == "原剧本.md"


def test_frontend_doc_upload_entry_wiring():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = adapter_source()
    # 工作室①②明确按钮 + 建议文件名提醒
    assert 'id="pdUploadSourceDoc"' in html and "上传原剧本" in html
    assert "建议文件名「原剧本.md」" in html
    assert 'id="pdUploadImplantDoc"' in html and "上传剧本" in html
    assert "建议文件名「剧本.md」" in html
    # 共用流程：预览统计 -> 弹窗确认 -> 导入；空文件拒绝文案
    assert "function pdUploadDoc" in js
    assert "/product-drama/docs/" in js
    assert "preview-upload?ep=" in js and "expected_mtime=" in js
    assert "空文件" in js and "确认导入" in js and "上传导入不计费" in js
    assert "pdUploadDoc('script-source'" in js
    assert "pdUploadDoc('product-implant'" in js
    # 节点文本①②同一入口
    assert "data-pd-upload-doc" in js
