"""漫剧新流程④设定图（共享资产）。

覆盖：跨集去重汇总/主列表口径/其他集折叠、共享人物表驱动、
产品类排除警告、提示词分类与不完整跳过不计费、差异化默认自动
（共享缓存/Muse¥0去重/付费确认闸门）、同脸参考与等待、生成通道
与确认闸门（mock）、下载失败重下载不扣费、素材库同名关联、
过期双向、未引用清理、空状态/隔离/付费禁用、前端守卫。
零费用：付费链全 mock/sentinel，绝不真调生图 API。
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pytest
from fastapi.testclient import TestClient

from app import manju_assets as ma
from app import media, pd_assets, styles
from app.config import settings
from app.project import Project

_REAL_ENSURE = pd_assets.ensure_character_prompts

TABLE = (
    "# 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
    "|---|---|---|---|---|\n"
    "| 林小满 | 26岁 | 服装厂质检员 | 前期：藏青工装外套配灰色直筒裤，"
    "高马尾，左手腕红绳；后期：米白针织开衫配深蓝长裙，低马尾，"
    "同一根红绳 | 嘴硬心软 |\n"
    "| 陈大山 | 40岁 | 服装厂厂长 | 灰色夹克配黑西裤，短发微秃 | 圆滑怕事 |\n")

EP1 = (
    "# 视频提示词\n\n"
    "## 段 1｜场 1｜服装厂车间 · 对质｜0:00–0:10｜10s｜1分镜\n\n"
    "**上传素材**：图片 1 = `01_林小满_前期.jpg`（林小满前期）、"
    "图片 2 = `s1_服装厂车间.jpg`（服装厂车间）、"
    "图片 3 = `旧账本.jpg`（旧账本）、"
    "图片 4 = `_ref_product.jpg`（产品包装）\n\n"
    "```\n国漫3D半写实，服装厂车间白天。林小满参考图片1，车间参考图片2。\n"
    "分镜1（0-10s）：中景，林小满站在流水线前翻开旧账本，"
    "林小满说：\"这笔账今天必须说清楚。\"\n```\n\n"
    "## 段 2｜场 1｜服装厂车间 · 追问｜0:10–0:20｜10s｜1分镜\n\n"
    "**上传素材**：图片 1 = `01_林小满_前期.jpg`（林小满前期）、"
    "图片 2 = `s1_服装厂车间.jpg`（服装厂车间）\n\n"
    "```\n国漫3D半写实，服装厂车间白天。林小满参考图片1。\n"
    "分镜1（0-10s）：近景，林小满攥紧衣角，林小满说：\"你别想糊弄过去。\"\n```\n")

EP2 = (
    "# 视频提示词\n\n"
    "## 段 1｜场 1｜夜校教室 · 重逢｜0:00–0:10｜10s｜1分镜\n\n"
    "**上传素材**：图片 1 = `01_林小满_前期.jpg`（林小满前期）、"
    "图片 2 = `01_林小满_后期.jpg`（林小满后期）、"
    "图片 3 = `s2_夜校教室.jpg`（夜校教室）、"
    "图片 4 = `s1_服装厂车间.jpg`（服装厂车间）\n\n"
    "```\n国漫3D半写实，夜校教室夜晚。林小满参考图片2。\n"
    "分镜1（0-10s）：中景，林小满坐在课桌前，林小满说：\"我想把学历补回来。\"\n```\n\n"
    "## 段 2｜场 1｜夜校教室 · 决心｜0:10–0:20｜10s｜1分镜\n\n"
    "**上传素材**：图片 1 = `01_林小满_后期.jpg`（林小满后期）、"
    "图片 2 = `s2_夜校教室.jpg`（夜校教室）\n\n"
    "```\n国漫3D半写实，夜校教室夜晚。林小满参考图片1。\n"
    "分镜1（0-10s）：近景，林小满抬头，林小满说：\"这次谁也拦不住我。\"\n```\n")


def _proj(tmp_path, monkeypatch, suite="api", selected=(1, 2),
          ep1=EP1, ep2=EP2, table=TABLE):
    root = tmp_path / "manju4"
    for ep in ("EP001", "EP002"):
        (root / "剧集" / ep).mkdir(parents=True)
    preset = styles._PRESET_BY_ID["photoreal_drama"]
    cfg = {"title": "漫剧④测试", "generation_suite": suite,
           "manju_drama": {"flow": "manju10",
                           "selected_episodes": list(selected)},
           "style_id": "photoreal_drama", "style_name": preset["name"],
           "style_prompt": preset["prompt"],
           "style_negative": preset["negative"],
           "format": {"aspect_ratio": "16:9"}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    # 零费用：差异化自动文本链默认 mock（专测差异化的用例自行覆盖）
    monkeypatch.setattr(
        pd_assets, "ensure_character_prompts",
        lambda *a, **k: {"status": "fallback", "note": "test mock"})
    monkeypatch.setattr(settings, "volcengine_image_configured", True)
    if table is not None:
        (root / "人物表.md").write_text(table, encoding="utf-8")
    for ep, doc in (("EP001", ep1), ("EP002", ep2)):
        (root / "剧集" / ep / "改编剧本.md").write_text(
            f"# {ep} 改编剧本\n\n## 人物表\n\n{TABLE}\n#### 第1场｜车间\n",
            encoding="utf-8")
        if doc is not None:
            (root / "剧集" / ep / "视频提示词.md").write_text(
                doc, encoding="utf-8")
    return Project(root)


def _by(d, key="assets"):
    return {a["file"]: a for a in d[key]}


# ------------------------------------------------------------ 汇总口径
def test_cross_episode_dedupe_main_other_excluded(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    d = ma.assets_status(p, 1)
    main, other, all_ = _by(d), _by(d, "other_episode_assets"), _by(d, "all_assets")
    # 同文件跨集一张卡；主列表只显当前集引用
    assert set(main) == {"01_林小满_前期.jpg", "s1_服装厂车间.jpg", "旧账本.jpg"}
    assert set(other) == {"01_林小满_后期.jpg", "s2_夜校教室.jpg"}
    assert len(all_) == 5 and d["shared_assets"] is True
    assert d["asset_home"] == "设定图"
    char = main["01_林小满_前期.jpg"]
    assert char["shared_across_episodes"] is True
    assert [(r["ep_id"], r["segment_count"])
            for r in char["reference_episodes"]] == [("EP001", 2), ("EP002", 1)]
    assert char["reference_segment_count"] == 3
    assert char["segment_count"] == 2          # 当前集口径
    assert d["episode_segment_counts"] == {1: 2, 2: 2}
    assert d["total_segment_count"] == 4
    # 其他集缺图不计当前集 missing
    assert {a["file"] for a in d["missing"]} == set(main)
    # 产品类排除 + 明示警告，无 product 卡
    assert [a["file"] for a in d["excluded_assets"]] == ["_ref_product.jpg"]
    assert any("产品" in w and "排除" in w for w in d["warnings"])
    assert all(a["kind"] not in ("product", "product_use") for a in all_.values())
    # 切到第2集主列表随之切换，共享卡仍一张
    d2 = ma.assets_status(p, 2)
    assert set(_by(d2)) == {"01_林小满_前期.jpg", "01_林小满_后期.jpg",
                            "s2_夜校教室.jpg", "s1_服装厂车间.jpg"}
    assert set(_by(d2, "other_episode_assets")) == {"旧账本.jpg"}


def test_shared_character_table_drives_prompts(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    d = ma.assets_status(p, 1)
    assert d["character_table"]["found"] is True
    char = _by(d)["01_林小满_前期.jpg"]
    assert "藏青工装" in char["prompt_raw"] and "26岁" in char["prompt_raw"]
    # 共享表优先于②表：改共享表造型，提示词随之变
    (p.root / "人物表.md").write_text(
        TABLE.replace("藏青工装外套", "墨绿风衣"), encoding="utf-8")
    char2 = _by(ma.assets_status(p, 1))["01_林小满_前期.jpg"]
    assert "墨绿风衣" in char2["prompt_raw"]


def test_prompt_classification_and_style_front(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    by = _by(ma.assets_status(p, 1))
    scene = by["s1_服装厂车间.jpg"]["prompt_raw"]
    assert "空镜" in scene or "无人" in scene or "没有人物" in scene
    char = by["01_林小满_前期.jpg"]["prompt_raw"]
    assert "三视图" in char
    prop = by["旧账本.jpg"]["prompt_raw"]
    assert "旧账本" in prop
    # 画风硬约束在提示词前部
    preset = styles._PRESET_BY_ID["photoreal_drama"]
    assert preset["prompt"][:12] in char[:200] or "超写实" in char[:200]


def test_incomplete_prompt_batch_skip_no_charge(tmp_path, monkeypatch):
    ep1 = EP1.replace("图片 3 = `旧账本.jpg`（旧账本）、",
                      "图片 3 = `道具.jpg`（道具）、").replace(
                      "翻开旧账本", "站在流水线前")
    p = _proj(tmp_path, monkeypatch, ep1=ep1)
    d = ma.assets_status(p, 1)
    bad = _by(d)["道具.jpg"]
    assert bad["prompt_incomplete"] is True
    seen = []
    def fake_run_image(prompt, **kw):
        seen.append(kw["anchor_label"])
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}
    monkeypatch.setattr(media, "run_image", fake_run_image)
    scope = ma.build_scope(p, 1)
    out = pd_assets.generate_assets(p, "EP001", suite="api", confirm=True,
                                    scope=scope)
    skipped = [r for r in out["results"]
               if r["status"].startswith("skipped_incomplete")]
    assert [r["file"] for r in skipped] == ["道具.jpg"]
    assert "道具" not in seen            # 不计费不调用
    assert skipped[0].get("note") or skipped[0].get("prompt_note")
    # 生成落共享目录
    assert (p.root / "设定图" / "01_林小满_前期.jpg").is_file() or \
        list((p.root / "设定图").glob("01_林小满_前期*"))


def test_excluded_kind_custom_upload_blocked(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    scope = ma.build_scope(p, 1)
    with pytest.raises(ValueError, match="产品"):
        pd_assets.custom_asset(p, "EP001", kind="product", name="产品包装",
                               file_id="_ref_product.jpg", suite="muse",
                               preview=True, scope=scope)
    with pytest.raises(ValueError, match="产品"):
        pd_assets.upload_custom_asset(
            p, "EP001", kind="product_use", name="产品使用",
            file_id="x_使用.jpg", filename="x.jpg", data=b"img", scope=scope)


# ------------------------------------------------------------ 差异化/同脸
def test_differentiation_shared_cache_and_muse_dedupe(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="muse")
    monkeypatch.setattr(pd_assets, "ensure_character_prompts", _REAL_ENSURE)
    scope = ma.build_scope(p, 1)
    cache = pd_assets.character_prompt_cache(p, "EP001", scope)
    assert cache["target"].startswith("设定图/")
    out = pd_assets.ensure_character_prompts(p, "EP001", suite="muse",
                                             scope=scope)
    assert out["status"] in ("muse_task", "pending", "queued"), out
    tasks = list((p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json"))
    assert len(tasks) == 1
    task = json.loads(tasks[0].read_text(encoding="utf-8"))
    blob = json.dumps(task, ensure_ascii=False)
    assert "人物表.md" in blob and "EP002" in blob   # 源含共享表+两集
    assert "漫剧" in blob
    # 同源去重：再 ensure 不建第二任务
    pd_assets.ensure_character_prompts(p, "EP001", suite="muse", scope=scope)
    assert len(list((p.root / "剧集" / "EP001" / ".muse-tasks")
                    .glob("*.json"))) == 1


def test_differentiation_paid_needs_confirm(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="api")
    monkeypatch.setattr(pd_assets, "ensure_character_prompts", _REAL_ENSURE)
    scope = ma.build_scope(p, 1)
    out = pd_assets.ensure_character_prompts(p, "EP001", suite="api",
                                             confirm=False, scope=scope)
    assert out["status"] == "needs_confirm"


def test_same_face_later_look_reference_and_waiting(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    d = ma.assets_status(p, 2)
    later = _by(d)["01_林小满_后期.jpg"]
    assert later["reference"]["file"] == "01_林小满_前期.jpg"
    assert "同脸" in later["prompt_raw"] or "同一张脸" in later["prompt_raw"]
    seen = []
    def fake_run_image(prompt, **kw):
        seen.append((kw["anchor_label"], kw.get("reference_image")))
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}
    monkeypatch.setattr(media, "run_image", fake_run_image)
    scope = ma.build_scope(p, 2)
    out = pd_assets.generate_assets(
        p, "EP002", suite="api", confirm=True,
        files=["01_林小满_后期.jpg"], scope=scope)
    assert out["results"][0]["status"] == "waiting_reference"
    assert seen == []                            # 首套缺失等待不扣费
    out = pd_assets.generate_assets(
        p, "EP002", suite="api", confirm=True,
        files=["01_林小满_后期.jpg", "01_林小满_前期.jpg"], scope=scope)
    assert [s[0] for s in seen] == ["01_林小满_前期", "01_林小满_后期"]
    assert seen[1][1] and "01_林小满_前期" in seen[1][1]


# ------------------------------------------------------------ 生成/下载/素材库
def test_muse_task_target_shared_home(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="muse")
    scope = ma.build_scope(p, 1)
    out = pd_assets.generate_assets(p, "EP001", suite="muse",
                                    files=["s1_服装厂车间.jpg"], scope=scope)
    assert out["results"][0]["status"] == "muse_task"
    tasks = [json.loads(f.read_text(encoding="utf-8"))
             for f in (p.root / "剧集" / "EP001" / ".muse-tasks").glob("*.json")]
    assert any("设定图" in json.dumps(t, ensure_ascii=False)
               and "s1_服装厂车间" in json.dumps(t, ensure_ascii=False)
               for t in tasks)


def test_download_failed_redownload_no_regenerate(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    scope = ma.build_scope(p, 1)
    # 下载失败记录在 EP002 账本（跨集查找口径）
    monkeypatch.setattr(
        media, "latest_download_failed",
        lambda pid, ep="EP001": (
            {"旧账本": {"id": "job-dl-1", "error": "下载失败 http 502",
                        "created_at": "2026-12-22"}}
            if ep == "EP002" else {}))
    d = ma.assets_status(p, 1)                   # 跨集 ledger 查找
    card = _by(d)["旧账本.jpg"]
    assert card.get("download_failed") or card.get("generated_pending_download")
    calls = []
    monkeypatch.setattr(media, "run_image",
                        lambda *a, **k: calls.append(1))
    dl = tmp_path / "dl.jpg"
    dl.write_bytes(b"img")
    monkeypatch.setattr(media, "redownload_image_job",
                        lambda job_id: {"output_path": str(dl)})
    out = pd_assets.redownload_asset(p, "EP001", kind="prop", name="旧账本",
                                     file_id="旧账本.jpg", scope=scope)
    assert out["status"] == "redownloaded"
    assert (p.root / "设定图" / "旧账本.jpg").is_file()
    assert calls == []                           # 重新下载绝不重新生成


def test_library_same_name_auto_link_shared(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    lib = p.root / "素材库"
    lib.mkdir(parents=True, exist_ok=True)
    (lib / "旧账本.jpg").write_bytes(b"lib-img")
    d = ma.assets_status(p, 1)
    card = _by(d)["旧账本.jpg"]
    assert card["exists"] is True
    assert (p.root / "设定图" / "旧账本.jpg").is_file()


def test_unreferenced_cleanup_keeps_other_episode(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = p.root / "设定图"
    home.mkdir(parents=True)
    (home / "s2_夜校教室.jpg").write_bytes(b"img")     # EP002 在用
    (home / "孤儿图.jpg").write_bytes(b"img")
    (home / "_ref_product.jpg").write_bytes(b"img")    # 排除类不算孤儿
    d = ma.assets_status(p, 1)
    unref = {a["file"] for a in d["unreferenced"]}
    assert unref == {"孤儿图.jpg"}
    scope = ma.build_scope(p, 1)
    out = pd_assets.cleanup_unreferenced_assets(
        p, "EP001", files=["孤儿图.jpg"], scope=scope)
    assert not (home / "孤儿图.jpg").exists()
    assert (home / "s2_夜校教室.jpg").exists()
    assert list((home / "历史").rglob("孤儿图.jpg"))   # 清理到备份


def test_stale_bidirectional_style_and_segments(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    def fake_run_image(prompt, **kw):
        out = Path(kw["out_dir"]) / f"{kw['anchor_label']}_v1.jpeg"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"img")
        return {"output_path": str(out), "version": 1}
    monkeypatch.setattr(media, "run_image", fake_run_image)
    pd_assets.generate_assets(p, "EP001", suite="api", confirm=True,
                              scope=ma.build_scope(p, 1))
    d = ma.assets_status(p, 1)
    assert all(not a["stale"] for a in d["assets"])    # 完整当前不假过期
    # ③变更后标过期+原因
    time.sleep(0.02)
    (p.root / "人物表.md").write_text(
        TABLE.replace("藏青工装外套", "墨绿风衣"), encoding="utf-8")
    d2 = ma.assets_status(p, 1)
    assert any(a["stale"] and a["stale_reasons"] for a in d2["assets"])


def test_empty_states(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, selected=())
    d = ma.assets_status(p, None)
    assert d["assets"] == [] and "①" in d["empty_reason"]
    with pytest.raises(ValueError):
        ma.resolve_episode(p, 1)
    p2 = _proj(tmp_path / "b", monkeypatch, ep1=None)
    d2 = ma.assets_status(p2, 1)
    assert "③" in (d2["empty_reason"] or "") or d2["warnings"]


# ------------------------------------------------------------ API/隔离/闸门
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, users, web_common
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


def _api_project(client, pid="manju_a4"):
    from test_manju_segments import SOURCE, _adapted, _segments_doc
    r = client.post("/api/projects", json={
        "id": pid, "title": "漫剧④", "aspect": "16:9",
        "target_seconds": None, "form": "漫剧新流程", "note": ""})
    assert r.status_code == 201, r.text
    assert client.put(f"/api/projects/{pid}/manju/source",
                      json={"text": SOURCE, "filename": "原著.txt"}
                      ).status_code == 200
    assert client.put(f"/api/projects/{pid}/manju/selection",
                      json={"episodes": [1, 2]}).status_code == 200
    for ch in (1, 2):
        assert client.put(f"/api/projects/{pid}/manju/adapt/{ch}/doc",
                          json={"text": _adapted(ch)}).status_code == 200
        assert client.put(f"/api/projects/{pid}/manju/segments/{ch}/doc",
                          json={"text": _segments_doc(_adapted(ch))}
                          ).status_code == 200
    return pid


def test_api_assets_isolation_and_gates(client, monkeypatch):
    _login(client, "alice")
    _api_project(client)
    r = client.get("/api/projects/manju_a4/manju/assets?episode=1")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["shared_assets"] is True and d["current_episode"] == 1
    assert d["assets"] and "paid_allowed" in d
    # 未勾选集操作 400
    assert client.get("/api/projects/manju_a4/manju/assets?episode=3"
                      ).status_code == 400
    # 付费生成无 confirm 拦截；非 Seedream 通道拒绝（scene=manju）
    r = client.post("/api/projects/manju_a4/manju/assets/generate?episode=1",
                    json={"scene": "manju", "provider": "volcengine",
                          "model": "doubao-seedream-5-0-flash-260915"})
    assert r.status_code in (400, 409), r.text
    r = client.post("/api/projects/manju_a4/manju/assets/generate?episode=1",
                    json={"scene": "manju", "confirm": True,
                          "provider": "minimax", "model": "image-01"})
    assert r.status_code == 400 and "Seedream" in r.text
    # 产品类单张拦截
    r = client.post("/api/projects/manju_a4/manju/assets/custom?episode=1",
                    json={"kind": "product", "name": "产品包装",
                          "file_id": "_ref_product.jpg", "preview": True})
    assert r.status_code == 400
    # 账号隔离：bob 看不到
    client.post("/api/logout")
    _login(client, "bob")
    assert client.get("/api/projects/manju_a4/manju/assets?episode=1"
                      ).status_code == 404


def test_api_muse_batch_job_and_cancel(client, monkeypatch):
    _login(client, "alice")
    _api_project(client, pid="manju_a4m")
    r = client.post("/api/projects/manju_a4m/manju/assets/generate?episode=1",
                    json={"scene": "manju", "suite": "muse"})
    assert r.status_code == 202, r.text
    # 先取消再查跨集可见：Muse 批量建任务很快，中间插一次状态查询
    # 会让批次先跑完、取消变 400（竞态），取消后 job 仍跨集可见
    r = client.post(
        "/api/projects/manju_a4m/manju/assets/generate/cancel?episode=1",
        json={})
    assert r.status_code == 200, r.text
    d = client.get("/api/projects/manju_a4m/manju/assets?episode=2").json()
    assert d["batch_job"] is not None            # job 跨集可见（MANJU 键）


def test_frontend_guards():
    from _adapter_src import adapter_source
    src = adapter_source()
    for token in ("paintPdAssetsBox", "s4ManjuNew", "共享目录：设定图/",
                  "其他选中集引用", "跨集共享", "漫剧④只保留 Seedream / Muse",
                  "④设定图 →", "⑤逐段生成 →",
                  "data-manju-asset-ep", "已排除", "产品类引用"):
        assert token in src, token
    # 通道只在确认框：漫剧页无常驻通道下拉
    manju = src.split("function s4ManjuNew")[1].split("function sManjuLegacy")[0] \
        if "function sManjuLegacy" in src.split("function s4ManjuNew")[1] \
        else src.split("function s4ManjuNew")[1]
    assert "pdChannelOptions" not in manju.split("paintPdAssetsBox")[0]
