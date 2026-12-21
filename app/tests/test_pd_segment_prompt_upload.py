"""③上传视频提示词（2026-12-16 用户要求）：预览解析校验、确认导入写回
视频提示词.md、旧版备份历史、0 段拒绝不覆盖、异名文件保存为视频提示词.md、
GBK 解码、付费禁用账号可上传、前端三处入口接线。全部 tmp mock，不计费。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from tests.test_product_drama_segments import DOC
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"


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
    r = c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"})
    assert r.status_code == 200, r.text
    r = c.post("/api/projects", json={"id": "up_drama", "title": "上传提示词测试",
                                     "aspect": "9:16", "target_seconds": 600,
                                     "form": "商品短剧"})
    assert r.status_code == 201, r.text
    return c, tmp_path


def _ep(tmp):
    return tmp / "projects" / "up_drama" / "剧集" / "EP001"


def _upload(c, name, data, preview=False, **params):
    kind = "preview-upload" if preview else "upload"
    return c.post(f"/api/projects/up_drama/product-drama/segment-prompts/{kind}",
                  params=params,
                  files={"file": (name, data, "text/markdown")})


def test_preview_then_import_with_backup(env):
    c, tmp = env
    ep = _ep(tmp)
    (ep / "视频提示词.md").write_text("# 旧版段提示词\n旧内容\n", encoding="utf-8")
    # 预览只解析不落盘
    r = _upload(c, "视频提示词.md", DOC.encode("utf-8"), preview=True)
    assert r.status_code == 200, r.text
    pv = r.json()
    assert pv["can_import"] is True and pv["segment_count"] == 2
    assert pv["total_seconds"] == 23.6 and pv["asset_count"] == 3
    assert pv["errors"] == [] and pv["existing"] is True
    assert (ep / "视频提示词.md").read_text(encoding="utf-8").startswith("# 旧版")
    # 确认导入：写回同源文档，旧版备份历史，④清单按新提示词提取
    r = _upload(c, "视频提示词.md", DOC.encode("utf-8"),
                expected_mtime=pv["existing_mtime"])
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["ok"] is True and out["segment_count"] == 2
    assert out["backup"].endswith("历史/视频提示词_v1.md")
    assert (ep / "视频提示词.md").read_text(encoding="utf-8") == DOC
    assert "旧内容" in (ep / "历史" / "视频提示词_v1.md").read_text(encoding="utf-8")
    assert out["assets"]["segment_count"] == 2
    assert {a["file"] for a in out["assets"]["assets"]} == {
        "s1_街道.jpg", "01_小林.jpg", "_ref_product.png"}
    segs = c.get("/api/projects/up_drama/product-drama/segments").json()
    assert len(segs["segments"]) == 2  # ⑤段卡片按新段数重建


def test_zero_segments_rejected_without_overwrite(env):
    c, tmp = env
    ep = _ep(tmp)
    (ep / "视频提示词.md").write_text(DOC, encoding="utf-8")
    bad = "# 随手写的\n没有段标题\n".encode("utf-8")
    pv = _upload(c, "视频提示词.md", bad, preview=True).json()
    assert pv["can_import"] is False and pv["segment_count"] == 0
    r = _upload(c, "视频提示词.md", bad)
    assert r.status_code == 400 and "未解析到任何段" in r.json()["detail"]
    assert (ep / "视频提示词.md").read_text(encoding="utf-8") == DOC
    assert not (ep / "历史").exists()


def test_foreign_name_and_gbk_and_bad_ext(env):
    c, tmp = env
    ep = _ep(tmp)
    # 异名文件不拦截，保存为 视频提示词.md；GBK 编码兜底解码
    r = _upload(c, "订婚宴分镜提示词.txt", DOC.encode("gbk"))
    assert r.status_code == 201, r.text
    assert r.json()["save_as"] == "视频提示词.md"
    assert r.json()["encoding"] == "GBK"
    assert (ep / "视频提示词.md").read_text(encoding="utf-8") == DOC
    # 非 md/txt 明确拒绝
    r = _upload(c, "提示词.docx", DOC.encode("utf-8"))
    assert r.status_code == 400 and ".md" in r.json()["detail"]


def test_paid_disabled_user_can_upload(env):
    c, tmp = env
    # alice 建自己的项目，管理员关其付费功能后仍可上传导入（不计费）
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
    r = c.post("/api/projects/alice_drama/product-drama/segment-prompts/upload",
               files={"file": ("视频提示词.md", DOC.encode("utf-8"),
                               "text/markdown")})
    assert r.status_code == 201, r.text
    assert r.json()["segment_count"] == 2


def test_frontend_upload_entry_wiring():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    js = adapter_source()
    # 工作室③面板明确按钮 + 建议文件名提醒
    assert 'id="pdUploadPrompts"' in html and "上传视频提示词" in html
    assert "建议文件名「视频提示词.md」" in html
    # 共用流程：预览校验 -> 弹窗确认 -> 导入；0 段拒绝文案
    assert "function pdUploadSegmentPrompts" in js
    assert "/product-drama/segment-prompts/" in js
    assert "preview-upload?ep=" in js and "expected_mtime=" in js
    assert "未解析到任何段" in js and "确认导入" in js
    assert "上传导入不计费" in js
    # 节点文本③与节点③⑤段卡片同一入口
    assert "data-pd-upload-prompts" in js
    assert 'id="nodeSegUploadPrompts"' in js
