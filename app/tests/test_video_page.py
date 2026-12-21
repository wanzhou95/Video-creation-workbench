"""/video 项目化视频生成页：独立路由/存储、项目与图片管理、挂图匹配、
单段/批量生成预览确认、状态流转与重启恢复（mock，不真实计费）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = adapter_source()
INDEX = (ROOT / "app/web/index.html").read_text(encoding="utf-8")

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users, video_page
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass-1", "user")
    users.create_user("bob", "bob-pass-1", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return TestClient(main.app), video_page


def login(client, name):
    r = client.post("/api/login",
                    json={"username": name, "password": f"{name}-pass-1"})
    assert r.status_code == 200, r.text


def make_project(client, title="掀桌"):
    r = client.post("/api/video/projects",
                    json={"title": title, "aspect": "9:16"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def upload(client, pid, name="C01_张佳琳.jpg", overwrite=0):
    return client.post(
        f"/api/video/projects/{pid}/images?overwrite={overwrite}",
        files=[("files", (name, PNG, "image/jpeg"))])


def test_video_route_same_shell_and_api_401(env):
    client, _ = env
    assert client.get("/video").status_code == 200
    assert client.get("/video").text == client.get("/").text
    assert client.get("/video/").status_code == 200
    assert client.get("/api/video/projects").status_code == 401
    assert "const VIDEO_MODE = /^\\/video\\/?$/.test(location.pathname);" \
        in ADAPTER
    assert "if (VIDEO_MODE) { videoLanding(); return; }" in ADAPTER
    # /video 去掉最左应用导航列：节点/Muse 入口不建、CSS 隐藏整列
    assert "if (STUDIO_MODE || VIDEO_MODE) return;" in ADAPTER
    assert "body.video-mode .sidebar" in INDEX
    assert "data-video-nav" not in ADAPTER
    # 左侧项目列表 + 右侧详情（图片/生成/已生成视频），无项目空状态引导
    assert "项目列表" in ADAPTER and "data-vp-proj" in ADAPTER
    assert "项目图片" in ADAPTER and "已生成视频 / 段列表" in ADAPTER
    assert "先新建一个项目" in ADAPTER
    assert "localStorage.getItem('vpPid')" in ADAPTER
    assert "localStorage.setItem('vpPid', VP.pid)" in ADAPTER
    # 模型下拉只剩 Seedance 2.5（Ciyuan）
    assert "VP.models['seedance-2.5']" in ADAPTER
    assert "localStorage.getItem('vpModel')" not in ADAPTER


def test_project_crud_isolation_and_soft_delete(env):
    client, _ = env
    login(client, "alice")
    pid = make_project(client)
    assert [p["id"] for p in
            client.get("/api/video/projects").json()["projects"]] == [pid]
    r = client.put(f"/api/video/projects/{pid}", json={"title": "新名"})
    assert r.json()["title"] == "新名"
    # bob 看不见也访问不了 alice 的项目（统一 404）
    login(client, "bob")
    assert client.get("/api/video/projects").json()["projects"] == []
    assert client.get(f"/api/video/projects/{pid}").status_code == 404
    # 管理员全见
    login(client, "boss")
    assert client.get(f"/api/video/projects/{pid}").status_code == 200
    # 软删：列表消失、目录进 .trash 可恢复
    login(client, "alice")
    r = client.post(f"/api/video/projects/{pid}/delete")
    assert r.json()["recoverable"] is True
    assert client.get("/api/video/projects").json()["projects"] == []
    from app.config import settings
    assert list((settings.app_data_dir / "video_projects" / ".trash")
                .iterdir())


def test_image_upload_rename_delete_and_conflict(env):
    client, _ = env
    login(client, "alice")
    pid = make_project(client)
    assert upload(client, pid).status_code == 201
    assert upload(client, pid, "S01_麻将室.png").status_code == 201
    # 同名冲突 409，确认覆盖后可传
    assert upload(client, pid).status_code == 409
    assert upload(client, pid, overwrite=1).status_code == 201
    # 格式校验
    bad = client.post(f"/api/video/projects/{pid}/images",
                      files=[("files", ("x.gif", PNG, "image/gif"))])
    assert bad.status_code == 400
    # 重命名 + 预览文件可达
    r = client.put(f"/api/video/projects/{pid}/images/C01_张佳琳.jpg",
                   json={"new_name": "C01_佳琳.jpg"})
    assert r.status_code == 200, r.text
    assert client.get(
        f"/api/video/projects/{pid}/images/C01_佳琳.jpg/file"
    ).status_code == 200
    # 删除移入回收站
    assert client.delete(
        f"/api/video/projects/{pid}/images/S01_麻将室.png"
    ).status_code == 200
    detail = client.get(f"/api/video/projects/{pid}").json()
    assert [i["name"] for i in detail["images"]] == ["C01_佳琳.jpg"]


def test_match_refs_declared_named_and_missing(env):
    _, vp = env
    images = ["C01_张佳琳.jpg", "S01_麻将室.jpg", "P01_羽绒服.jpg"]
    m = vp.match_refs("上传素材：图1=S01、图2=C01\n图1场景里图2走进来", images)
    assert m["refs"] == ["S01_麻将室.jpg", "C01_张佳琳.jpg"]
    assert m["missing"] == []
    # 直接写名字/编码自动挂
    m = vp.match_refs("张佳琳站在麻将室，穿着 P01", images)
    assert set(m["refs"]) == set(images)
    # 声明了但没有的图报缺图
    m = vp.match_refs("上传素材：图1=C99\n图1特写", images)
    assert m["refs"] == [] and m["missing"] == ["C99"]
    assert any("缺图" in w for w in m["warnings"])
    # 只引用图号无声明无挂图时警告
    m = vp.match_refs("图1里的人说话", images)
    assert any("没声明" in w for w in m["warnings"])


def test_preview_price_refs_and_paid_gate(env, monkeypatch):
    client, vp = env
    from app import users
    login(client, "alice")
    pid = make_project(client)
    upload(client, pid)
    r = client.post(f"/api/video/projects/{pid}/segments/preview", json={
        "prompt": "上传素材：图1=C01\n图1走进房间", "model": "seedance-2.5",
        "duration": 11.8, "resolution": "480P", "aspect": "9:16"})
    assert r.status_code == 200, r.text
    pv = r.json()
    assert pv["refs"] == ["C01_张佳琳.jpg"]
    assert pv["estimated_cost"] == 2.04      # 11.8→12s × 0.17
    assert pv["platform_seconds"] == 12 and "按12s生成/计费" in pv["duration_note"]
    # 不传分辨率默认 480P；手动 720P 保留
    pv = client.post(f"/api/video/projects/{pid}/segments/preview", json={
        "prompt": "图1=C01 走进房间", "model": "seedance-2.5",
        "duration": 10}).json()
    assert pv["resolution"] == "480P" and pv["estimated_cost"] == 1.7
    seg720 = client.post(f"/api/video/projects/{pid}/segments", json={
        "prompt": "图1=C01 走进房间", "model": "seedance-2.5",
        "duration": 10, "resolution": "720P"}).json()
    assert seg720["resolution"] == "720P"
    assert pv["paid_allowed"] is True
    # 建段草稿 + 未 confirm 付费生成被闸门拦
    seg = client.post(f"/api/video/projects/{pid}/segments", json={
        "prompt": "上传素材：图1=C01\n图1走进房间", "model": "seedance-2.5",
        "duration": 11.8, "resolution": "480P"}).json()
    r = client.post(
        f"/api/video/projects/{pid}/segments/{seg['id']}/generate",
        json={"confirm": False})
    assert r.status_code == 400 and "confirm" in r.json()["detail"]
    # 付费禁用账号：Seedance 2.5 生成 403（/video 无免费模型）
    rec = users.get_user("alice")
    users.set_paid_enabled("alice", False)
    assert rec is not None
    r = client.post(
        f"/api/video/projects/{pid}/segments/{seg['id']}/generate",
        json={"confirm": True})
    assert r.status_code == 403


def test_only_seedance25_and_legacy_draft_migration(env, monkeypatch):
    client, vp = env
    login(client, "alice")
    # 模型接口只剩 Seedance 2.5（Ciyuan），分辨率 480/720
    models = client.get("/api/video/models").json()["models"]
    assert list(models) == ["seedance-2.5"]
    assert models["seedance-2.5"]["resolutions"] == ["480P", "720P"]
    pid = make_project(client)
    upload(client, pid)
    # 其他模型预览/建段/批量一律明确拒绝
    for bad in ("muse", "wan3", "minimax-h3", "seedance"):
        r = client.post(f"/api/video/projects/{pid}/segments/preview", json={
            "prompt": "图1=C01 走进房间", "model": bad,
            "duration": 10, "resolution": "480P"})
        assert r.status_code == 400 and "只支持" in r.json()["detail"], bad
        r = client.post(f"/api/video/projects/{pid}/segments", json={
            "prompt": "图1=C01 走进房间", "model": bad,
            "duration": 10, "resolution": "480P"})
        assert r.status_code == 400, bad
    # 720P 价格联动：10s × 0.31
    pv = client.post(f"/api/video/projects/{pid}/segments/preview", json={
        "prompt": "图1=C01 走进房间", "model": "seedance-2.5",
        "duration": 10, "resolution": "720P"}).json()
    assert pv["estimated_cost"] == 3.1
    # 旧模型草稿：明示 legacy，不迁移直接生成被拒，确认迁移后才跑
    user = {"username": "alice", "role": "user"}
    seg = vp.create_segment(user, pid, prompt="图1=C01 掀桌",
                            model="seedance-2.5", duration=10,
                            resolution="480P")
    vp._update_segment(pid, seg["id"], model="muse", estimated_cost=0)
    detail = client.get(f"/api/video/projects/{pid}").json()
    old = detail["segments"][0]
    assert old["legacy_model"] is True and "旧模型段" in old["model_notice"]
    with pytest.raises(ValueError, match="只支持"):
        vp.generate_segment(user, pid, seg["id"], confirm=True)
    def fake_run(pid_, seg_, out, client=None):
        assert seg_["model"] == "seedance-2.5"
        out.write_bytes(b"fake-mp4")
    monkeypatch.setattr(vp, "_run_paid", fake_run)
    out = vp.generate_segment(user, pid, seg["id"], confirm=True,
                              model="seedance-2.5")
    assert out["model"] == "seedance-2.5" and out["legacy_model"] is False
    for _ in range(50):
        cur = vp.project_detail(user, pid)["segments"][0]
        if cur["status"] == "succeeded":
            break
        import time
        time.sleep(0.1)
    assert cur["status"] == "succeeded" and cur["has_output"] is True
    # 已完成旧模型段不受影响：成片仍可下载，提示重生才迁移
    vp._update_segment(pid, seg["id"], model="wan3")
    cur = vp.project_detail(user, pid)["segments"][0]
    assert cur["status"] == "succeeded" and cur["has_output"] is True
    assert "已完成成片不受影响" in cur["model_notice"]


def test_paid_generate_persists_provider_id_and_recovers(env, monkeypatch):
    client, vp = env
    login(client, "alice")
    pid = make_project(client)
    upload(client, pid)
    user = {"username": "alice", "role": "user"}
    seg = vp.create_segment(user, pid, prompt="图1=C01 张佳琳走进房间",
                            model="seedance-2.5", duration=10,
                            resolution="480P")
    # mock 平台：提交即回调持久化任务 id，成片落盘
    def fake_run(pid_, seg_, out, client=None):
        vp._progress(pid_, seg_["id"])(
            phase="polling", provider_task_id="XM-123",
            provider_status="processing", charged=True)
        out.write_bytes(b"fake-mp4")
    monkeypatch.setattr(vp, "_run_paid", fake_run)
    out = vp.generate_segment(user, pid, seg["id"], confirm=True)
    assert out["status"] == "generating"
    for _ in range(50):
        cur = vp.project_detail(user, pid)["segments"][0]
        if cur["status"] == "succeeded":
            break
        import time
        time.sleep(0.1)
    assert cur["status"] == "succeeded"
    assert cur["provider_task_id"] == "XM-123" and cur["charged"] is True
    # 重启恢复：generating+平台 id 只轮询；无 id 标 unknown 拦截
    seg2 = vp.create_segment(user, pid, prompt="第二段", model="seedance-2.5",
                             duration=10, resolution="720P")
    vp._update_segment(pid, seg2["id"], status="generating",
                       provider_task_id="task-9",
                       output=f"videos/{seg2['id']}_v1.mp4", version=1)
    seg3 = vp.create_segment(user, pid, prompt="第三段", model="seedance-2.5",
                             duration=10, resolution="720P")
    vp._update_segment(pid, seg3["id"], status="generating",
                       output=f"videos/{seg3['id']}_v1.mp4", version=1)
    resumed = []
    monkeypatch.setattr(
        vp, "_resume_paid",
        lambda pid_, seg_, out, client=None: (
            resumed.append(seg_["provider_task_id"]),
            out.write_bytes(b"recovered")))
    vp.recover_all()
    for _ in range(50):
        segs = {s["id"]: s
                for s in vp.project_detail(user, pid)["segments"]}
        if segs.get(seg2["id"], {}).get("status") == "succeeded":
            break
        import time
        time.sleep(0.1)
    assert resumed == ["task-9"]
    assert segs[seg2["id"]]["status"] == "succeeded"
    assert segs[seg3["id"]]["status"] == "unknown"
    with pytest.raises(vp.ConflictError):
        vp.generate_segment(user, pid, seg3["id"], confirm=True)
    vp.resolve_unknown(user, pid, seg3["id"])
    assert vp.project_detail(user, pid)["segments"][-1]["status"] == "draft"


def test_batch_parse_plain_text_segments(env):
    client, _ = env
    login(client, "alice")
    pid = make_project(client)
    upload(client, pid)
    upload(client, pid, "S01_麻将室.jpg")
    text = (
        "场 1｜麻将室\n"
        "段 1｜掀桌\n"
        "上传素材：图 1 = S01、图 2 = C01\n"
        "分镜1（0-5s）：图1场景，图2张佳琳掀桌\n"
        "分镜2（5-11.8s）：图2特写\n"
        "段 2｜对峙\n"
        "上传素材：图 1 = C01\n"
        "分镜1（0-10s）：图1站着不动\n")
    r = client.post(f"/api/video/projects/{pid}/segments/batch-parse", json={
        "text": text, "model": "seedance-2.5"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["created"]) == 2 and body["errors"] == []
    first = body["created"][0]
    assert first["duration"] == 11.8 and first["resolution"] == "480P"
    assert first["refs"] == ["S01_麻将室.jpg", "C01_张佳琳.jpg"]
    assert first["status"] == "draft"
    # 解析不到段明确报错带诊断
    r = client.post(f"/api/video/projects/{pid}/segments/batch-parse",
                    json={"text": "随便写点什么", "model": "seedance-2.5"})
    assert r.status_code == 400 and "解析不到段落" in r.json()["detail"]


def test_frontend_video_controls_present():
    for marker in ("applyVideoChrome", "paintVideoPage", "vpGenerate",
                   "vpBatchParse", "vpGenAll", "生成全部未完成",
                   "批量粘贴整份拆段", "已核对，解除拦截",
                   "data-vp-img-rename", "vpRefreshPreview"):
        assert marker in ADAPTER, marker
    # 轮询只重绘段列表（不整页闪）
    assert "paintVideoSegments();   // 只重绘段列表" in ADAPTER
    # 默认 480P；去掉最左应用导航列，项目列表即左列，退出走顶部头像
    assert "localStorage.getItem('vpResolution') || '480P'" in ADAPTER
    assert "body.video-mode .sidebar" in INDEX
    assert "data-video-nav" not in ADAPTER
    assert 'id="accountAvatar"' in INDEX
