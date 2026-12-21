"""账号付费权限：默认允许/管理员开关/普通账号改权限被拒/被禁账号付费生成
全入口服务端拦截且 Muse ¥0 可用/管理员不受限。全部 tmp mock，不计费。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"
DENIED = "未开通付费功能"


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
    return TestClient(main.app), tmp_path


def _login(c, u, p):
    c.post("/api/logout")
    r = c.post("/api/login", json={"username": u, "password": p})
    assert r.status_code == 200, r.text
    return r.json()


def _ban_alice(c):
    _login(c, "boss", "boss-pass-1")
    r = c.put("/api/admin/users/alice/paid", json={"paid_enabled": False})
    assert r.status_code == 200 and r.json()["paid_enabled"] is False
    _login(c, "alice", "alice-pass")


def test_default_allowed_and_legacy_field_missing(env):
    c, _ = env
    from app import users
    # 存量账号无 paid_enabled 字段默认允许；管理员永远允许
    assert users.paid_enabled({"username": "old", "role": "user"}) is True
    assert users.paid_enabled({"username": "boss", "role": "admin",
                               "paid_enabled": False}) is True
    assert users.public({"username": "old", "role": "user"})["paid_enabled"] is True
    body = _login(c, "alice", "alice-pass")
    assert body["paid_enabled"] is True
    assert c.get("/api/session").json()["paid_enabled"] is True
    _login(c, "boss", "boss-pass-1")
    listed = {u["username"]: u for u in c.get("/api/admin/users").json()}
    assert listed["alice"]["paid_enabled"] is True
    assert listed["boss"]["paid_enabled"] is True
    # 新建账号默认允许
    r = c.post("/api/admin/users",
               json={"username": "carol", "password": "carol-pass", "role": "user"})
    assert r.status_code == 200 and r.json()["paid_enabled"] is True


def test_admin_toggle_and_normal_user_cannot(env):
    c, _ = env
    _login(c, "alice", "alice-pass")
    # 普通账号改自己/他人权限都被拒
    assert c.put("/api/admin/users/alice/paid",
                 json={"paid_enabled": False}).status_code == 403
    assert c.put("/api/admin/users/boss/paid",
                 json={"paid_enabled": False}).status_code == 403
    _login(c, "boss", "boss-pass-1")
    # 管理员账号不可关
    r = c.put("/api/admin/users/boss/paid", json={"paid_enabled": False})
    assert r.status_code == 400 and "永远允许" in r.json()["detail"]
    # 不存在的账号 400
    assert c.put("/api/admin/users/ghost/paid",
                 json={"paid_enabled": False}).status_code == 400
    # 关 alice：已登录 session 立即生效（回查 users.json，不等重登）
    _login(c, "alice", "alice-pass")
    assert c.get("/api/session").json()["paid_enabled"] is True
    _login(c, "boss", "boss-pass-1")
    assert c.put("/api/admin/users/alice/paid",
                 json={"paid_enabled": False}).json()["paid_enabled"] is False
    listed = {u["username"]: u for u in c.get("/api/admin/users").json()}
    assert listed["alice"]["paid_enabled"] is False
    _login(c, "alice", "alice-pass")
    assert c.get("/api/session").json()["paid_enabled"] is False
    # 重新开通恢复
    _login(c, "boss", "boss-pass-1")
    c.put("/api/admin/users/alice/paid", json={"paid_enabled": True})
    _login(c, "alice", "alice-pass")
    assert c.get("/api/session").json()["paid_enabled"] is True


def test_creation_paid_blocked_muse_ok(env):
    c, _ = env
    _login(c, "alice", "alice-pass")
    # 权限被关之前建好的付费记录，关后 confirm/retry 也要拦
    r = c.post("/api/create-video/records",
               data={"prompt": "猫看海", "model": "wan3", "mode": "text_to_video",
                     "duration": "5", "aspect": "16:9", "resolution": "720P"})
    assert r.status_code == 201, r.text
    paid_rid = r.json()["id"]
    _ban_alice(c)
    pv = c.post("/api/create-video/preview",
                json={"prompt": "猫", "model": "wan3", "mode": "text_to_video",
                      "duration": 5, "aspect": "16:9", "resolution": "720P",
                      "image_count": 0}).json()
    assert pv["paid_allowed"] is False  # 预览不计费但提前提示无权限
    r = c.post(f"/api/create-video/records/{paid_rid}/confirm")
    assert r.status_code == 403 and DENIED in r.json()["detail"]
    assert c.post(f"/api/create-video/records/{paid_rid}/retry").status_code == 403
    # 付费视频/图片模型不建记录
    before = len(c.get("/api/create-video/records").json())
    r = c.post("/api/create-video/records",
               data={"prompt": "猫", "model": "seedance", "mode": "text_to_video",
                     "duration": "5", "aspect": "16:9", "resolution": "720P"})
    assert r.status_code == 403 and DENIED in r.json()["detail"]
    r = c.post("/api/create-image/records",
               data={"prompt": "猫", "model": "volcengine",
                     "mode": "text_to_image", "aspect": "16:9"})
    assert r.status_code == 403 and DENIED in r.json()["detail"]
    # 登记 ¥0 的付费通道（Kolors）同样拦
    r = c.post("/api/create-image/records",
               data={"prompt": "猫", "model": "siliconflow",
                     "mode": "text_to_image", "aspect": "16:9"})
    assert r.status_code == 403
    assert len(c.get("/api/create-video/records").json()) == before
    # Muse ¥0 仍可建任务
    r = c.post("/api/create-video/records",
               data={"prompt": "猫看海", "model": "muse", "mode": "text_to_video",
                     "duration": "10", "aspect": "16:9", "resolution": "720P"})
    assert r.status_code == 201, r.text
    r = c.post(f"/api/create-video/records/{r.json()['id']}/confirm")
    assert r.status_code == 200 and r.json()["status"] == "generating"
    assert r.json()["task_id"].startswith("MT-")


def test_studio_node_canvas_paid_blocked_muse_ok(env):
    c, _ = env
    _login(c, "alice", "alice-pass")
    r = c.post("/api/projects", json={"id": "alice_pd", "title": "商品测试",
                                     "aspect": "9:16", "target_seconds": 60,
                                     "form": "商品短剧"})
    assert r.status_code == 201, r.text
    assert c.put("/api/projects/alice_pd/nodes/suite",
                 json={"model": "seedance-2.5"}).status_code == 200
    _ban_alice(c)
    base = "/api/projects/alice_pd"
    blocked = [
        ("post", f"{base}/run/write", None),                       # 文本阶段 API
        ("post", f"{base}/produce/run", {"shot": "1-1", "confirm": True}),
        ("post", f"{base}/produce/run-batch?confirm=true", {}),
        ("post", f"{base}/produce/voice",
         {"text": "你好", "confirm": True}),                       # 配音 TTS
        ("post", f"{base}/produce/image",
         {"prompt": "猫", "confirm": True}),
        ("post", f"{base}/produce/anchors", {"confirm": True}),
        ("post", f"{base}/nodes/generate",
         {"suite": "api", "kind": "image", "mode": "text_to_image",
          "prompt": "猫", "confirm": True}),
        ("post", f"{base}/nodes/generate",
         {"suite": "api", "kind": "text", "mode": "text",
          "prompt": "写一句", "confirm": True}),
        ("post", f"{base}/nodes/generate",
         {"suite": "api", "kind": "voice", "mode": "tts",
          "prompt": "你好", "confirm": True}),
        ("post", f"{base}/nodes/generate",
         {"suite": "api", "kind": "video", "mode": "text_to_video",
          "prompt": "猫", "confirm": True, "params": {"duration": 5}}),
        ("post", f"{base}/nodes/asset/regenerate",
         {"ref": "REF-X", "confirm": True}),
        ("post", f"{base}/canvas/generate",
         {"target_id": "free-1", "kind": "image", "mode": "text_to_image",
          "prompt": "猫", "suite": "api", "confirm": True}),
        ("post", f"{base}/video-tree/keyframe?action=generate&suite=api&confirm=true",
         None),
        ("post", f"{base}/video-tree/dubbing?suite=api", None),
        ("post", f"{base}/product-drama/segments/1/generate",
         {"confirm": True}),
        ("post", f"{base}/product-drama/assets/custom",
         {"kind": "character", "name": "小林", "prompt": "设定图",
          "suite": "api", "confirm": True}),
    ]
    for method, url, body in blocked:
        r = getattr(c, method)(url, json=body) if body is not None \
            else getattr(c, method)(url)
        assert r.status_code == 403 and DENIED in r.json()["detail"], (url, r.text)
    # 预览不计费可看，但带 paid_allowed=false 提前提示
    r = c.post(f"{base}/nodes/generate",
               json={"suite": "api", "kind": "image", "mode": "text_to_image",
                     "prompt": "猫", "preview": True})
    assert r.status_code == 200 and r.json()["paid_allowed"] is False
    r = c.get(f"{base}/produce/preview")
    assert r.status_code in (200, 400)  # 无分镜时 400 亦可，不因权限拦预览
    if r.status_code == 200:
        assert r.json()["paid_allowed"] is False
    # 产品图复制原图免费路径不被权限拦（无上传图时报上传错误而非 403）
    r = c.post(f"{base}/product-drama/assets/custom",
               json={"kind": "product", "name": "产品", "suite": "api",
                     "confirm": True})
    assert r.status_code == 400 and DENIED not in r.json()["detail"]
    # Muse 节点任务仍可建
    r = c.post(f"{base}/nodes/generate",
               json={"suite": "muse", "kind": "image", "mode": "text_to_image",
                     "prompt": "橘猫设定图", "name": "橘猫", "category": "character"})
    assert r.status_code == 200, r.text
    assert r.json()["suite"] == "muse" and r.json()["task"]["task_id"]
    # Muse 套文本阶段仍可建任务（先给①灵感输入，生成前置校验口径）
    assert c.put(f"{base}/nodes/suite", json={"model": "muse"}).status_code == 200
    c.put(f"{base}/product-drama/settings", json={"inspiration": "女主翻身"})
    r = c.post(f"{base}/run/script-source")
    assert r.status_code == 202 and r.json()["suite"] == "muse", r.text


def test_product_drama_assets_segments_auto_blocked(env):
    c, tmp = env
    from tests.test_product_drama_segments import DOC
    _login(c, "alice", "alice-pass")
    r = c.post("/api/projects", json={"id": "alice_auto", "title": "自动化测试",
                                     "aspect": "16:9", "target_seconds": 60,
                                     "form": "商品短剧"})
    assert r.status_code == 201, r.text
    ep = tmp / "projects" / "alice_auto" / "剧集" / "EP001"
    (ep / "视频提示词.md").write_text(DOC, encoding="utf-8")
    c.put("/api/projects/alice_auto/product-drama/settings",
          json={"inspiration": "女主翻身",
                "product": {"name": "测试产品", "selling_points": "卖点",
                            "price": "9.9"}})
    assert c.put("/api/projects/alice_auto/nodes/suite",
                 json={"model": "seedance-2.5"}).status_code == 200
    _ban_alice(c)
    base = "/api/projects/alice_auto"
    # ④设定图缺图生成（非产品图）被拦
    r = c.post(f"{base}/product-drama/assets/generate",
               json={"suite": "api", "confirm": True})
    assert r.status_code == 403 and DENIED in r.json()["detail"]
    # 补齐设定图文件后⑤一键全部也被拦（有待生成段时）
    from app import pd_assets, pd_common
    from app.project import Project
    proj = Project(tmp / "projects" / "alice_auto")
    home = pd_common.asset_home(proj.root)
    home.mkdir(parents=True, exist_ok=True)
    for a in pd_assets.assets_status(proj)["assets"]:
        (home / a["file"]).write_bytes(b"fake")
    r = c.post(f"{base}/product-drama/segments/generate-all",
               json={"confirm": True})
    assert r.status_code == 403 and DENIED in r.json()["detail"]
    # 一键自动化：preview 带拦截项，start 开始前 403，不跑到一半
    pv = c.get(f"{base}/product-drama/auto/preview",
               params={"target_step": 5}).json()
    assert pv["paid_allowed"] is False
    assert any(DENIED in b for b in pv["blockers"])
    r = c.post(f"{base}/product-drama/auto/start",
               json={"target_step": 5, "confirm": True})
    assert r.status_code == 403 and DENIED in r.json()["detail"]
    # 切 Muse 套后自动化 preview 无付费拦截
    assert c.put(f"{base}/nodes/suite", json={"model": "muse"}).status_code == 200
    pv = c.get(f"{base}/product-drama/auto/preview",
               params={"target_step": 5}).json()
    assert not any(DENIED in b for b in pv["blockers"])


def test_admin_unrestricted(env):
    c, _ = env
    _ban_alice(c)
    _login(c, "boss", "boss-pass-1")
    assert c.get("/api/session").json()["paid_enabled"] is True
    pv = c.post("/api/create-video/preview",
                json={"prompt": "猫", "model": "wan3", "mode": "text_to_video",
                      "duration": 5, "aspect": "16:9", "resolution": "720P",
                      "image_count": 0}).json()
    assert pv["paid_allowed"] is True
    # 管理员建付费创作记录不被权限拦（confirm 前不计费，随后删除）
    r = c.post("/api/create-video/records",
               data={"prompt": "猫", "model": "wan3", "mode": "text_to_video",
                     "duration": "5", "aspect": "16:9", "resolution": "720P"})
    assert r.status_code == 201, r.text
    assert c.delete(f"/api/create-video/records/{r.json()['id']}").status_code == 200
    # 管理员配音 confirm=false 走计费闸门 400，不是权限 403
    r = c.post("/api/projects", json={"id": "boss_pd", "title": "管理员项目",
                                     "aspect": "9:16", "target_seconds": 60,
                                     "form": "商品短剧"})
    assert r.status_code == 201
    r = c.post("/api/projects/boss_pd/produce/voice",
               json={"text": "你好", "confirm": False})
    assert r.status_code == 400 and DENIED not in r.json()["detail"]


def test_frontend_paid_controls():
    js = adapter_source()
    html = (WEB / "index.html").read_text(encoding="utf-8")
    canvas = (WEB / "canvas3.js").read_text(encoding="utf-8")
    # 账号管理：状态标签 + 开关 + 管理员禁用说明 + 调权限接口
    for s in ("付费功能：允许", "付费功能：禁止", "data-paid-toggle",
              "管理员不可关", "/paid", "开通付费功能", "关闭付费功能",
              "新增账号", "改密码", "升为管理员", "删除"):
        assert s in js, s
    # 创作页/节点/顶部选择器置灰标注
    assert "未开通付费功能" in js and "PAID_ENABLED" in js
    assert "__PAID_ENABLED" in html and "未开通付费功能" in html
    assert "__PAID_ENABLED" in canvas and "未开通付费功能" in canvas
