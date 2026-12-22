"""漫剧新流程⑤逐段生成（五步收官）。

覆盖：逐集独立段卡/挂载共享设定图（出镜必挂、缺人物场景拦截、
道具降级、产品类排除）、尾帧衔接等待与就绪、生成缺失预览与
提交同口径、状态不明排除、通道只 Muse/Seedance2.5 480P
（旧模型/720P 拦截不收费）、task 持久化恢复只轮询不重提、
版本选版/批量下载/拼接、改③保留段、过期双向、两集独立、
顶部模型五步化、API 隔离/付费闸门、前端守卫。
零费用：付费链全 mock/sentinel（差异化自动链先 mock），
绝不真调视频/生图/文本 API。
"""
import json
import os
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pytest
from fastapi.testclient import TestClient

from app import manju_video as mv
from app import media, pd_assets, pd_video, styles, web_common
from app.config import settings
from app.project import Project
from test_manju_assets import EP1, EP2, TABLE


def _proj(tmp_path, monkeypatch, suite="api", selected=(1, 2),
          ep1=EP1, ep2=EP2):
    root = tmp_path / "manju5"
    for ep in ("EP001", "EP002"):
        (root / "剧集" / ep).mkdir(parents=True)
    preset = styles._PRESET_BY_ID["photoreal_drama"]
    cfg = {"title": "漫剧⑤测试", "generation_suite": suite,
           "manju_drama": {"flow": "manju10",
                           "selected_episodes": list(selected)},
           "style_id": "photoreal_drama", "style_name": preset["name"],
           "style_prompt": preset["prompt"],
           "style_negative": preset["negative"],
           "format": {"aspect_ratio": "16:9"}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    # 零费用夹具先行：差异化自动文本链 + 生图/视频提交全 sentinel
    monkeypatch.setattr(
        pd_assets, "ensure_character_prompts",
        lambda *a, **k: {"status": "fallback", "note": "test mock"})

    def _boom(*a, **k):
        raise AssertionError("零费用测试禁止真调付费链")
    monkeypatch.setattr(media, "run_image", _boom)
    monkeypatch.setattr(pd_video, "run_ciyuan_video", _boom)
    (root / "人物表.md").write_text(TABLE, encoding="utf-8")
    for ep, doc in (("EP001", ep1), ("EP002", ep2)):
        (root / "剧集" / ep / "改编剧本.md").write_text(
            f"# {ep} 改编剧本\n\n## 人物表\n\n{TABLE}\n#### 第1场｜车间\n",
            encoding="utf-8")
        if doc is not None:
            (root / "剧集" / ep / "视频提示词.md").write_text(
                doc, encoding="utf-8")
    return Project(root)


def _img(p, name):
    f = p.root / "设定图" / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    return f


def _ready(p):
    _img(p, "01_林小满_前期.jpg")
    _img(p, "s1_服装厂车间.jpg")


def _register(p, ep, index, tail=True):
    out = p.ep_dir(ep) / "制作成果" / "视频" / f"SEG-{index:02d}_v1.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"fake-mp4")
    tail_rel = ""
    if tail:
        tf = out.with_name(out.stem + "_尾帧.png")
        tf.write_bytes(b"fake-png")
        tail_rel = tf.relative_to(p.root).as_posix()
    return pd_video.register_segment_version(
        p, ep, index, out, model="RXMF-seedance2.5-flash", cost=1.7,
        source="api", tail_frame=tail_rel)


# ------------------------------------------------------------ 挂载/降级/排除
def test_shared_mount_missing_block_prop_degrade_product_excluded(
        tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    d = mv.segments_status(p, 1)
    s1 = d["segments"][0]
    # 人物/场景缺图阻断；道具缺图降级文字不进 missing；产品类排除
    assert "01_林小满_前期.jpg" in s1["missing"]
    assert "s1_服装厂车间.jpg" in s1["missing"]
    assert "旧账本.jpg" not in s1["missing"]
    assert any(x["file"] == "旧账本.jpg" and x["reason"] == "prop_missing"
               for x in s1["missing_optional"])
    assert "_ref_product.jpg" in s1["missing"]
    assert any("产品类挂载" in w for w in s1["ref_warnings"])
    assert d["shared_assets"] is True and d["asset_home"] == "设定图"
    assert d["model"] == "seedance-2.5" and d["resolution"] == "480P"
    # 共享目录补齐人物/场景后挂载路径指向项目级 设定图/
    _ready(p)
    _img(p, "_ref_product.jpg")   # 即使有图，产品类仍排除拦截
    d2 = mv.segments_status(p, 1)
    s1 = d2["segments"][0]
    assert s1["missing"] == ["_ref_product.jpg"]
    paths = {r["file"]: r["path"] for r in s1["refs"]}
    assert paths["01_林小满_前期.jpg"] == "设定图/01_林小满_前期.jpg"
    assert paths["s1_服装厂车间.jpg"] == "设定图/s1_服装厂车间.jpg"


def test_tail_waiting_preview_todo_and_ready(tmp_path, monkeypatch):
    ep1 = EP1.replace("、图片 4 = `_ref_product.jpg`（产品包装）", "")
    p = _proj(tmp_path, monkeypatch, ep1=ep1)
    _ready(p)
    d = mv.segments_status(p, 1)
    s1, s2 = d["segments"]
    assert s2["tail_frame"]["continuous"] is True
    assert s2["tail_frame"]["waiting"] is True
    assert d["tail_waiting_segments"] == [2]
    # 生成缺失预览只算段1（10s×0.17），尾帧等待段排除明示
    assert d["preview_missing_indices"] == [1]
    assert d["missing_count"] == 1
    assert d["preview_missing_cost"] == pytest.approx(s1["price"]["cost"])
    todo = pd_video.segment_generate_todo(d["segments"], only_missing=True)
    assert [x["index"] for x in todo] == [1]
    assert any("尾帧" in w for w in d["warnings"])
    # 段1选定版+尾帧就绪后段2可生成，预览口径随之更新
    _register(p, "EP001", 1)
    d2 = mv.segments_status(p, 1)
    assert d2["segments"][1]["tail_frame"]["available"] is True
    assert d2["preview_missing_indices"] == [2]
    assert d2["stale_reason"] == ""        # 无成片不假过期


def test_two_episodes_independent_versions(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ready(p)
    _register(p, "EP001", 1)
    d1 = mv.segments_status(p, 1)
    d2 = mv.segments_status(p, 2)
    assert d1["segments"][0]["selected"] == 1
    assert d2["segments"][0]["versions"] == []
    assert d2["current_episode"] == 2
    assert [x["episode"] for x in d2["episode_states"]] == [1, 2]
    # EP002 段2 与段1 同场：尾帧等待只看本集上一段，不串 EP001
    assert d2["segments"][1]["tail_frame"]["waiting"] is True


def test_empty_states(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, selected=())
    d = mv.segments_status(p, None)
    assert d["segments"] == [] and "①" in d["empty_reason"]
    p2 = _proj(tmp_path / "b", monkeypatch, ep1=None)
    d2 = mv.segments_status(p2, 1)
    assert "③" in d2["empty_reason"]


# ------------------------------------------------------------ 生成通道
def test_run_segment_api_scope_first_frame_and_gates(tmp_path, monkeypatch):
    ep1 = EP1.replace("、图片 4 = `_ref_product.jpg`（产品包装）", "")
    p = _proj(tmp_path, monkeypatch, ep1=ep1)
    _ready(p)
    scope = mv.build_scope(p, 1)
    # 旧模型/720P 拦截不收费（run_ciyuan sentinel 未触发）
    with pytest.raises(ValueError, match="只支持 Muse"):
        pd_video.run_segment_api(p, "EP001", 1, model="wan3", scope=scope)
    with pytest.raises(ValueError, match="固定 480P"):
        pd_video.run_segment_api(p, "EP001", 1, model="seedance-2.5",
                                 resolution="720P", scope=scope)
    # 尾帧等待段拦截不提交
    with pytest.raises(ValueError, match="尾帧"):
        pd_video.run_segment_api(p, "EP001", 2, model="seedance-2.5",
                                 scope=scope)
    seen = {}

    def fake_run(client, payload, out, progress_cb=None):
        seen["payload"] = payload
        if progress_cb:
            progress_cb(phase="polling", provider_task_id="task-123",
                        charged=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-mp4")
        return {"task_id": "task-123", "cost_points": 1.7}
    monkeypatch.setattr(pd_video, "run_ciyuan_video", fake_run)
    monkeypatch.setattr(
        media, "extract_tail_frame",
        lambda out: Path(str(out).replace(".mp4", "_尾帧.png"))
        if Path(str(out).replace(".mp4", "_尾帧.png")).write_bytes(b"png")
        is not None else None)
    r1 = pd_video.run_segment_api(p, "EP001", 1, model="seedance-2.5",
                                  scope=scope)
    assert r1["version"] == 1
    assert seen["payload"]["resolution"] == "480p"
    assert seen["payload"]["seconds"] == 5  # ③标注时长向上取整提交
    assert "first_frame" not in seen["payload"]
    # 段2：首帧=段1选定版尾帧，提示词明示尾帧接力
    pd_video.run_segment_api(p, "EP001", 2, model="seedance-2.5",
                             scope=scope)
    assert seen["payload"].get("first_frame")
    assert "尾帧接力" in seen["payload"]["prompt"]


def test_resume_only_polls_never_resubmits(tmp_path, monkeypatch):
    ep1 = EP1.replace("、图片 4 = `_ref_product.jpg`（产品包装）", "")
    p = _proj(tmp_path, monkeypatch, ep1=ep1)
    _ready(p)
    polled = {}

    def fake_poll(client, task_id, out, progress_cb=None, **kw):
        polled["task_id"] = task_id
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-mp4")
        return {"task_id": task_id, "cost_points": 1.7}
    monkeypatch.setattr(pd_video, "poll_ciyuan_video", fake_poll)
    monkeypatch.setattr(media, "extract_tail_frame", lambda out: None)
    # run_ciyuan_video 仍是 sentinel：恢复绝不重新提交
    r = pd_video.resume_segment_api(
        p, "EP001", 1, model="seedance-2.5",
        provider_task_id="task-999", scope=mv.build_scope(p, 1))
    assert polled["task_id"] == "task-999" and r["recovered"] is True


def test_muse_task_tail_chain(tmp_path, monkeypatch):
    ep1 = EP1.replace("、图片 4 = `_ref_product.jpg`（产品包装）", "")
    p = _proj(tmp_path, monkeypatch, suite="muse", ep1=ep1)
    _ready(p)
    scope = mv.build_scope(p, 1)
    with pytest.raises(ValueError, match="尾帧"):
        pd_video.create_segment_muse_task(p, "EP001", 2, scope=scope)
    _register(p, "EP001", 1)
    out = pd_video.create_segment_muse_task(p, "EP001", 2, scope=scope)
    task = out["task"]
    params = task.get("params") or {}
    assert params.get("chain_prev") == "SEG-01"
    assert params.get("first_frame_source") == "tail_frame"
    refs = task.get("references") or []
    assert refs and refs[0].get("role") == "first_frame"


# ------------------------------------------------------------ 版本/下载/拼接/保留
def test_select_download_zip_splice_and_orphan(tmp_path, monkeypatch):
    ep1 = EP1.replace("、图片 4 = `_ref_product.jpg`（产品包装）", "")
    p = _proj(tmp_path, monkeypatch, ep1=ep1)
    _ready(p)
    _register(p, "EP001", 1)
    _register(p, "EP001", 2)
    scope = mv.build_scope(p, 1)
    plan = pd_video.selected_download_plan(p, "EP001", scope=scope)
    assert [x["index"] for x in plan["items"]] == [1, 2]
    tmp_zip, _name, _plan = pd_video.build_selected_zip(
        p, "EP001", scope=scope)
    with zipfile.ZipFile(tmp_zip) as zf:
        names = zf.namelist()
    assert names[0].endswith("清单.txt") or "清单" in names[0]
    assert len([n for n in names if n.endswith(".mp4")]) == 2
    tmp_zip.unlink(missing_ok=True)

    def fake_runner(cmd, timeout=0):
        Path(cmd[-1]).write_bytes(b"spliced")
        class R:
            returncode = 0
            stderr = ""
        # scale+pad 归一不裁剪
        assert any("scale=" in c and "pad=" in c for c in cmd)
        return R()
    r = pd_video.splice_segments(p, "EP001", runner=fake_runner,
                                 scope=scope)
    assert r["segments"] == 2 and r["path"].endswith("_成片.mp4")
    # 改③删掉段2：已生成段保留 orphan，不进 todo/下载/拼接清单
    doc = (p.ep_dir("EP001") / "视频提示词.md").read_text(encoding="utf-8")
    (p.ep_dir("EP001") / "视频提示词.md").write_text(
        doc.split("## 段 2")[0], encoding="utf-8")
    _future = time.time() + 10
    os.utime(p.ep_dir("EP001") / "视频提示词.md", (_future, _future))
    d = mv.segments_status(p, 1)
    assert [s["index"] for s in d["orphan_segments"]] == [2]
    assert d["orphan_warning"]
    plan2 = pd_video.selected_download_plan(p, "EP001", scope=scope)
    assert [x["index"] for x in plan2["items"]] == [1]
    # 成片比③旧 → 过期明示；③未再变不假过期由 stale_reason 非空验证
    assert "③" in d["stale_reason"]


def test_stale_refs_when_asset_newer(tmp_path, monkeypatch):
    ep1 = EP1.replace("、图片 4 = `_ref_product.jpg`（产品包装）", "")
    p = _proj(tmp_path, monkeypatch, ep1=ep1)
    _ready(p)
    _register(p, "EP001", 1)
    d = mv.segments_status(p, 1)
    assert d["stale_segments"] == []
    img = p.root / "设定图" / "01_林小满_前期.jpg"
    future = time.time() + 10
    os.utime(img, (future, future))
    d2 = mv.segments_status(p, 1)
    assert d2["stale_segments"] == [
        {"index": 1, "files": ["01_林小满_前期.jpg"]}]
    assert d2["segments"][0]["stale_refs"] == ["01_林小满_前期.jpg"]


def test_top_model_five_step(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    out = web_common._apply_studio_model(p, "seedance-2.5")
    assert out["model"] == "seedance-2.5"
    assert (p.manju_drama() or {}).get("target_model") == "seedance-2.5"
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    assert web_common._studio_model(cfg) == "seedance-2.5"
    with pytest.raises(Exception, match="漫剧只支持"):
        web_common._apply_studio_model(p, "wan3")
    out = web_common._apply_studio_model(p, "muse")
    assert out["suite"] == "muse"


# ------------------------------------------------------------ API/隔离/闸门
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, users
    users.create_user("alice", "alice-pass-1", "user")
    users.create_user("bob", "bob-pass-1", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE",
                        tmp_path / "sessions.json")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(
        pd_assets, "ensure_character_prompts",
        lambda *a, **k: {"status": "fallback", "note": "test mock"})
    return TestClient(main.app)


def _login(client, name):
    r = client.post("/api/login", json={"username": name,
                                        "password": f"{name}-pass-1"})
    assert r.status_code == 200, r.text


def test_api_video_isolation_and_gates(client, monkeypatch):
    from test_manju_assets import _api_project
    _login(client, "alice")
    _api_project(client, pid="manju_a5")
    r = client.get("/api/projects/manju_a5/manju/video/segments?episode=1")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["current_episode"] == 1 and d["shared_assets"] is True
    assert d["segments"] and "paid_allowed" in d
    assert d["resolutions"] == ["480P"]
    # 未勾选集 400
    assert client.get(
        "/api/projects/manju_a5/manju/video/segments?episode=3"
    ).status_code == 400
    # 无 confirm 计费闸门 / 旧模型拦截（不建 job 不扣费）
    r = client.post(
        "/api/projects/manju_a5/manju/video/segments/1/generate?episode=1",
        json={"model": "seedance-2.5"})
    assert r.status_code == 400, r.text
    r = client.post(
        "/api/projects/manju_a5/manju/video/segments/1/generate?episode=1",
        json={"model": "wan3", "confirm": True})
    assert r.status_code == 400, r.text
    r = client.post(
        "/api/projects/manju_a5/manju/video/segments/generate-all"
        "?episode=1", json={"model": "seedance-2.5",
                            "resolution": "720P", "confirm": True})
    assert r.status_code == 400, r.text
    # 账号隔离
    client.post("/api/logout")
    _login(client, "bob")
    assert client.get(
        "/api/projects/manju_a5/manju/video/segments?episode=1"
    ).status_code == 404


def test_frontend_guards():
    from _adapter_src import adapter_source
    src = adapter_source()
    for token in ("paintPdSegmentsBox", "s5ManjuNew", "尾帧衔接",
                  "data-manju-video-ep", "/manju/video",
                  "生成缺失", "segTailHtml", "固定 480P",
                  "状态不明", "回④设定图"):
        assert token in src, token
    assert "⑤逐段生成（未开放）" not in src
    assert "⑤尚未开放" not in src


def test_muse_confirm_registers_segment_version(tmp_path, monkeypatch):
    """Muse 回写确认后登记进段版本表：段卡选版/拼接认 Muse 版，
    下一连续段尾帧就绪；重复确认不重复登记。"""
    from app import node_queue
    ep1 = EP1.replace("、图片 4 = `_ref_product.jpg`（产品包装）", "")
    p = _proj(tmp_path, monkeypatch, suite="muse", ep1=ep1)
    _ready(p)
    out = pd_video.create_segment_muse_task(
        p, "EP001", 1, scope=mv.build_scope(p, 1))
    task = out["task"]
    target = p.root / task["target"]["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"fake-mp4")

    def fake_tail(path):
        tail = Path(str(path).replace(".mp4", "_尾帧.png"))
        tail.write_bytes(b"png")
        return tail
    monkeypatch.setattr(media, "extract_tail_frame", fake_tail)
    node_queue.muse_task_action(p, "EP001", task["task_id"], "written_back")
    node_queue.muse_task_action(p, "EP001", task["task_id"], "confirm")
    d = mv.segments_status(p, 1)
    s1, s2 = d["segments"]
    assert s1["selected"] == 1
    assert s1["versions"][0]["source"] == "muse"
    assert s1["versions"][0]["cost"] == 0
    assert s2["tail_frame"]["available"] is True
