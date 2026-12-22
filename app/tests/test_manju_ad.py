"""漫剧剧内独立广告单元。

覆盖：CRUD/时长来源/出镜人物缺图引导、产品原图上传覆盖备份与
挂载=上传原图不重绘、文案两路（灵感付费 mock/Muse 任务草稿+
粘贴解析预览）、段提示词③校验复用（覆盖/语速/挂载必挂/上限/
段长/重复/0段拒绝）、段生成预览 todo 口径、费用广告 vs 正剧
单独统计、插入拼接顺序与含广告成片独立、单独导出/批量下载、
删除影响确认、改文案保留已生成段、主线哈希不变、API 隔离/
付费闸门/确认闸门、前端守卫。
零费用：付费链全 mock/sentinel（差异化自动链先 mock），
绝不真调文本/生图/视频 API。
"""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pytest
from fastapi.testclient import TestClient

from app import costs, manju_ad as mad, media, pd_assets, pd_video, styles
from app import web_common
from app.config import settings
from app.project import Project
from test_manju_assets import EP1, EP2, TABLE
from test_manju_video import _proj, _ready, _register

COPY = (
    "#### 第1场｜厨房\n\n"
    "**林小满**：（惊喜）这块丝瓜抹布去油真快，擦一遍就干净了！\n"
    "**旁白**：（口播）丝瓜抹布九块九三片，厨房油污一擦没。\n")

AD_DOC = (
    "# 广告段提示词\n\n"
    "## 段 1｜场 1｜厨房 · 演示｜0:00–0:08｜8s｜1分镜\n\n"
    "**上传素材**：图片 1 = `01_林小满_前期.jpg`（林小满前期）、"
    "图片 2 = `s1_广告场景.jpg`（广告场景）、"
    "图片 3 = `产品原图.png`（产品包装原图）\n\n"
    "```\n超写实真人剧，厨房白天。林小满参考图片1，场景参考图片2，"
    "产品包装参考图片3原图不重绘。\n"
    "分镜1（0-8s）：中景，林小满拿丝瓜抹布擦灶台，"
    "林小满说：\"这块丝瓜抹布去油真快，擦一遍就干净了！\"\n```\n\n"
    "## 段 2｜场 1｜厨房 · 口播｜0:08–0:16｜8s｜1分镜\n\n"
    "**上传素材**：图片 1 = `01_林小满_前期.jpg`（林小满前期）、"
    "图片 2 = `s1_广告场景.jpg`（广告场景）、"
    "图片 3 = `产品原图.png`（产品包装原图）\n\n"
    "```\n超写实真人剧，厨房。林小满参考图片1，场景参考图片2，产品包装参考图片3原图。\n"
    "分镜1（0-8s）：近景，林小满举起抹布展示包装，"
    "旁白说：\"丝瓜抹布九块九三片，厨房油污一擦没。\"\n```\n")

PNG = b"\x89PNG\r\n\x1a\nfake-product-original"


def _ad(p, **kw):
    meta = mad.create_ad(
        p, name=kw.pop("name", "抹布广告"), product="丝瓜抹布",
        selling_points="去油不伤手", price_text="9.9元3片",
        characters=[{"name": "林小满", "look": "前期"}], **kw)
    return meta


def _ad_ready(p, ad_id="AD001"):
    _ready(p)
    mad.upload_image(p, ad_id, PNG, "包装.png", kind="product")
    mad.upload_image(p, ad_id, b"\xff\xd8scene", "厨房.jpg", kind="scene")
    mad.save_copy(p, ad_id, COPY)
    mad.save_segments(p, ad_id, AD_DOC)


def _hash_tree(root: Path, skip=("广告",)):
    out = {}
    for f in sorted(root.rglob("*")):
        if f.is_file() and f.relative_to(root).parts[0] not in skip:
            out[f.relative_to(root).as_posix()] = hashlib.sha256(
                f.read_bytes()).hexdigest()
    return out


# ------------------------------------------------------------ CRUD/人物/时长
def test_crud_duration_source_and_character_guide(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    assert mad.ads_payload(p)["ads"] == []
    assert "还没有广告单元" in mad.ads_payload(p)["empty_reason"]
    meta = _ad(p)
    assert meta["id"] == "AD001" and meta["target_seconds"] is None
    meta2 = mad.create_ad(p, name="第二支")
    assert meta2["id"] == "AD002"
    # 未知人物/造型拒绝，不静默替代
    with pytest.raises(ValueError, match="不在共享人物表"):
        mad.create_ad(p, characters=[{"name": "不存在"}])
    with pytest.raises(ValueError, match="没有造型"):
        mad.create_ad(p, characters=[{"name": "林小满", "look": "不存在"}])
    # 缺设定图明示引导④
    st = mad.ad_state(p, meta)
    assert st["character_state"][0]["exists"] is False
    assert "④" in st["character_state"][0]["guide"]
    # 时长：默认空按文案实际并标注来源；手动覆盖不一致警告
    mad.save_copy(p, "AD001", COPY)
    st = mad.ad_state(p, mad.load_meta(p, "AD001"))
    assert st["duration"]["source"] == "copy"
    assert "按文案实际" in st["duration"]["source_label"]
    mad.update_ad(p, "AD001", {"target_seconds": 60})
    st = mad.ad_state(p, mad.load_meta(p, "AD001"))
    assert st["duration"]["source"] == "manual"
    assert st["duration"]["warning"]
    # 不进分集清单：剧集目录只有 EP
    assert sorted(x.name for x in (p.root / "剧集").iterdir()) == [
        "EP001", "EP002"]


def test_product_original_upload_overwrite_backup_mount(
        tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ad(p)
    out = mad.upload_image(p, "AD001", PNG, "包装.png", kind="product")
    assert out["file"] == "产品原图.png"
    assert out["sha256"] == hashlib.sha256(PNG).hexdigest()
    # 覆盖同名先提醒不写，确认后旧图备份
    with pytest.raises(ValueError, match="confirm_overwrite"):
        mad.upload_image(p, "AD001", b"new", "x.png", kind="product")
    out2 = mad.upload_image(p, "AD001", PNG + b"v2", "x.png",
                            kind="product", confirm_overwrite=True)
    assert out2["backup"]
    assert (p.root / out2["backup"]).read_bytes() == PNG
    # 挂载文件 = 上传原图（广告目录），字节不变、无生图调用
    _ready(p)
    mad.upload_image(p, "AD001", b"\xff\xd8scene", "厨房.jpg", kind="scene")
    mad.save_copy(p, "AD001", COPY)
    mad.save_segments(p, "AD001", AD_DOC)
    d = mad.segments_status(p, "AD001")
    seg = d["segments"][0]
    paths = {r["file"]: r["path"] for r in seg["refs"]}
    assert paths["产品原图.png"] == "广告/AD001/产品图/产品原图.png"
    mounted = p.root / paths["产品原图.png"]
    assert mounted.read_bytes() == PNG + b"v2"
    assert seg["missing"] == []
    # 产品图不在共享设定图（不被④未引用清理）
    assert not (p.root / "设定图" / "产品原图.png").exists()


# ------------------------------------------------------------ 文案两路
def test_copy_paste_preview_reject_and_save(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ad(p)
    pv = mad.copy_preview(COPY)
    assert pv["ok"] and pv["dialogue_count"] == 2
    assert pv["speakers"] == ["林小满", "旁白"]
    assert pv["estimated_seconds"] > 0 and pv["planned_segments"] >= 1
    bad = mad.copy_preview("没有台词格式的散文")
    assert bad["ok"] is False and "场" in bad["errors"][0]
    with pytest.raises(ValueError, match="解析不到台词"):
        mad.save_copy(p, "AD001", "散文")
    out = mad.save_copy(p, "AD001", COPY)
    assert out["preview"]["dialogue_count"] == 2


class _FakeLLM:
    calls = []

    def __init__(self, reply):
        self.reply = reply
        self.cost_context = None

    def chat(self, messages, tools=None):
        _FakeLLM.calls.append((self.cost_context, messages[-1]["content"]))

        class R:
            text = self.reply
        return R()


def test_copy_paid_generate_mock_and_muse_draft(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ad(p)
    _FakeLLM.calls = []
    monkeypatch.setattr(mad, "_llm_client_factory",
                        lambda provider: _FakeLLM(COPY))
    out = mad.generate_copy_paid(p, "AD001", provider="ark",
                                 inspiration="厨房对比")
    assert out["draft_text"].strip() == COPY.strip()
    assert out["preview"]["ok"]
    # 账本上下文区分广告来源；草稿未落盘
    assert _FakeLLM.calls[0][0] == (p.root.name, "AD001", "manju-ad-copy")
    assert not (mad.ad_dir(p, "AD001") / "文案.md").exists()
    assert "9.9元3片" in _FakeLLM.calls[0][1]
    # Muse ¥0：建任务、巡检回写草稿、确认才生效
    task = mad.create_copy_task(p, "AD001", "厨房对比")
    assert task["task_id"] and task["status"] == "muse_task"
    draft = mad.ad_dir(p, "AD001") / "文案草稿.md"
    draft.write_text(COPY, encoding="utf-8")
    st = mad.draft_state(p, "AD001", "copy")
    assert st["exists"] and st["preview"]["ok"]
    mad.save_copy(p, "AD001", st["text"], source="Muse · ¥0")
    assert (mad.ad_dir(p, "AD001") / "文案.md").exists()


# ------------------------------------------------------------ 段提示词校验
def test_segments_validation_reuse_and_zero_reject(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ad(p)
    _ad_ready(p)
    pv = mad.segments_preview(p, "AD001", AD_DOC)
    assert pv["segment_count"] == 2 and pv["can_save"]
    assert pv["errors"] == []
    # 缺产品原图挂载
    no_prod = AD_DOC.replace("、图片 3 = `产品原图.png`（产品包装原图）", "")
    pv2 = mad.segments_preview(p, "AD001", no_prod)
    assert any("产品原图" in e for e in pv2["errors"])
    # 台词未覆盖
    miss = AD_DOC.replace("丝瓜抹布九块九三片，厨房油污一擦没。",
                          "别的台词。")
    pv3 = mad.segments_preview(p, "AD001", miss)
    assert any("覆盖" in e or "缺" in e for e in pv3["errors"])
    # 段长超限
    long_doc = AD_DOC.replace("｜8s｜", "｜40s｜", 1)
    pv4 = mad.segments_preview(p, "AD001", long_doc)
    assert any("5" in e and "28" in e for e in pv4["errors"])
    # 重复段
    dup = AD_DOC + AD_DOC.split("## 段 2")[1].join(
        ["\n## 段 3｜场 1｜厨房 · 口播｜0:16–0:24｜8s｜1分镜\n", ""]) \
        if False else AD_DOC.replace("段 2", "段 2") + "\n" + \
        AD_DOC[AD_DOC.index("## 段 2"):].replace("段 2", "段 3").replace(
            "0:08–0:16", "0:16–0:24")
    pv5 = mad.segments_preview(p, "AD001", dup)
    assert any("重复" in e for e in pv5["errors"])
    # 0 段拒绝保存并说明格式
    with pytest.raises(ValueError, match="0 段|解析不到"):
        mad.save_segments(p, "AD001", "没有段标题")
    # 系统规划挂载含场景+人物造型+产品原图
    plan = mad.segment_plan(p, mad.load_meta(p, "AD001"))
    files = [u["file"] for u in plan["segments"][0]["uploads"]]
    assert "产品原图.png" in files
    assert "01_林小满_前期.jpg" in files
    assert "s1_广告场景.jpg" in files


def test_segments_paid_generate_mock(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ad(p)
    _ready(p)
    mad.upload_image(p, "AD001", PNG, "包装.png", kind="product")
    mad.upload_image(p, "AD001", b"\xff\xd8s", "厨房.jpg", kind="scene")
    mad.save_copy(p, "AD001", COPY)
    _FakeLLM.calls = []
    monkeypatch.setattr(mad, "_llm_client_factory",
                        lambda provider: _FakeLLM(AD_DOC))
    out = mad.generate_segments_paid(p, "AD001", provider="zhipu")
    assert out["preview"]["segment_count"] == 2
    assert _FakeLLM.calls[0][0][2] == "manju-ad-segments"
    assert "产品原图.png" in _FakeLLM.calls[0][1]
    assert not (mad.ad_dir(p, "AD001") / "视频提示词.md").exists()


# ------------------------------------------------------------ 段生成/费用
def test_segments_status_preview_todo_and_missing_guide(
        tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ad(p)
    mad.save_copy(p, "AD001", COPY)
    mad.save_segments(p, "AD001", AD_DOC)
    d = mad.segments_status(p, "AD001")
    # 缺人物/场景/产品图明示，不静默替代
    assert d["segments"][0]["missing"]
    _ad_ready(p)
    d = mad.segments_status(p, "AD001")
    assert d["model"] == "seedance-2.5" and d["resolution"] == "480P"
    # 段2同场连续尾帧等待：预览只算段1（todo 口径同⑤）
    assert d["preview_missing_indices"] == [1]
    assert d["tail_waiting_segments"] == [2]
    assert d["preview_missing_cost"] > 0
    scope = mad.build_scope(p, "AD001")
    assert scope["ledger"] == {"source": "manju_ad", "ad_id": "AD001",
                               "manju_ad": True}


def test_costs_by_source_not_mixed():
    media_rows = [
        {"kind": "video", "status": "succeeded", "cost": 1.7,
         "params_json": json.dumps({"seconds": 10})},
        {"kind": "video", "status": "succeeded", "cost": 1.36,
         "params_json": json.dumps(
             {"seconds": 8, "source": "manju_ad", "ad_id": "AD001",
              "manju_ad": True})},
        {"kind": "video", "status": "failed", "cost": 0.5,
         "params_json": json.dumps(
             {"charged": True, "source": "manju_ad",
              "ad_id": "AD001"})},
    ]
    text_rows = [
        {"stage": "manju-ad-copy", "ep": "AD001", "cost": 0.2,
         "prompt_tokens": 100, "completion_tokens": 50},
        {"stage": "manju-adapt", "ep": "EP001", "cost": 1.0,
         "prompt_tokens": 100, "completion_tokens": 50},
    ]
    agg = costs.aggregate(media_rows, text_rows)
    bs = agg["by_source"]
    assert bs["ad"]["total"] == pytest.approx(2.06)
    assert bs["ad"]["video_count"] == 2 and bs["ad"]["text_count"] == 1
    assert bs["drama"]["total"] == pytest.approx(2.7)
    assert bs["by_ad"]["AD001"]["total"] == pytest.approx(2.06)
    assert agg["total_cost"] == pytest.approx(4.76)


def test_muse_segment_confirm_registers_ad_version(tmp_path, monkeypatch):
    from app import node_queue
    p = _proj(tmp_path, monkeypatch, suite="muse")
    _ad(p)
    _ad_ready(p)
    out = pd_video.create_segment_muse_task(
        p, "AD001", 1, scope=mad.build_scope(p, "AD001"))
    task = out["task"]
    assert (mad.ad_dir(p, "AD001") / ".muse-tasks").exists()
    assert "广告/AD001" in task["target"]["path"].replace("\\", "/")
    target = p.root / task["target"]["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"fake-mp4")
    monkeypatch.setattr(
        media, "extract_tail_frame",
        lambda path: Path(str(path).replace(".mp4", "_尾帧.png")))
    unit = str(mad.ad_dir(p, "AD001"))
    node_queue.muse_task_action(p, "AD001", task["task_id"],
                                "written_back", unit_dir=unit)
    node_queue.muse_task_action(p, "AD001", task["task_id"], "confirm",
                                unit_dir=unit)
    d = mad.segments_status(p, "AD001")
    assert d["segments"][0]["selected"] == 1
    assert d["segments"][0]["versions"][0]["source"] == "muse"
    # 主线段登记未被污染
    assert not (p.ep_dir("EP001") / "段版本.json").exists() or \
        "AD001" not in (p.ep_dir("EP001") / "段版本.json").read_text(
            encoding="utf-8")


# ------------------------------------------------------------ 插入/导出/删除
def _register_ad(p, index):
    out = (mad.ad_dir(p, "AD001") / "制作成果" / "视频"
           / f"SEG-{index:02d}_v1.mp4")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(b"ad-mp4")
    return pd_video.register_segment_version(
        p, "AD001", index, out, model="RXMF-seedance2.5-flash",
        cost=1.36, source="api", scope=mad.build_scope(p, "AD001"))


def test_insert_splice_order_and_independence(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ad(p)
    _ad_ready(p)
    _register(p, "EP001", 1)
    _register(p, "EP001", 2)
    _register_ad(p, 1)
    _register_ad(p, 2)
    # 插入点不存在明确报错
    with pytest.raises(ValueError, match="不存在|没有段"):
        mad.set_insert(p, "AD001", 1, 99)
    with pytest.raises(ValueError):
        mad.set_insert(p, "AD001", 9, 1)
    mad.set_insert(p, "AD001", 1, 1)
    # 正剧成片先存在，含广告拼接不覆盖
    main_splice = (p.ep_dir("EP001") / "制作成果" / "成片"
                   / f"{p.root.name}_EP001_成片.mp4")
    main_splice.parent.mkdir(parents=True, exist_ok=True)
    main_splice.write_bytes(b"main-splice")
    seen = {}

    def fake_runner(p_, clips, out, runner=None):
        seen["clips"] = [Path(c).name for c in clips]
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(b"with-ad")
        return {"path": str(out), "segments": len(clips)}
    monkeypatch.setattr(pd_video, "splice_clips", fake_runner)
    out = mad.splice_with_ad(p, "AD001")
    assert seen["clips"] == ["SEG-01_v1.mp4", "SEG-01_v1.mp4",
                             "SEG-02_v1.mp4", "SEG-02_v1.mp4"]
    assert "含广告" in out["path"] and "AD001" in out["path"]
    assert main_splice.read_bytes() == b"main-splice"
    assert out["order"] == ["EP001段1", "广告AD001段1", "广告AD001段2",
                            "EP001段2"]
    # 单独导出广告成片 + 批量下载顺序命名
    out2 = pd_video.splice_segments(p, "AD001",
                                    scope=mad.build_scope(p, "AD001"))
    assert "广告成片" in out2["path"]
    tmp_zip, zip_name, plan = pd_video.build_selected_zip(
        p, "AD001", scope=mad.build_scope(p, "AD001"))
    with zipfile.ZipFile(tmp_zip) as z:
        names = z.namelist()
    mp4s = [n for n in names if n.endswith(".mp4")]
    assert "段001" in mp4s[0] and "段002" in mp4s[1]


def test_delete_impact_confirm_and_retain_generated(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ad(p)
    _ad_ready(p)
    _register_ad(p, 1)
    imp = mad.delete_impact(p, "AD001")
    assert imp["segment_count"] == 2 and imp["version_count"] == 1
    assert "不受影响" in imp["message"]
    with pytest.raises(ValueError, match="confirm"):
        mad.delete_ad(p, "AD001", confirm=False)
    # 改文案/段不清空已生成广告段
    mad.save_copy(p, "AD001", COPY.replace("厨房", "灶台"))
    import os, time as _t
    _cf = mad.ad_dir(p, "AD001") / "文案.md"
    os.utime(_cf, (_t.time() + 5, _t.time() + 5))
    d = mad.segments_status(p, "AD001")
    assert d["segments"][0]["versions"]
    assert any("文案" in w for w in d["warnings"])
    out = mad.delete_ad(p, "AD001", confirm=True)
    assert out["deleted"] and not mad.ad_dir(p, "AD001").exists()
    assert (p.ep_dir("EP001") / "视频提示词.md").exists()


def test_mainline_hash_unchanged(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ready(p)
    before = _hash_tree(p.root)
    _ad(p)
    _ad_ready(p)
    _register_ad(p, 1)
    _register_ad(p, 2)
    mad.set_insert(p, "AD001", 1, 1)
    monkeypatch.setattr(
        pd_video, "splice_clips",
        lambda p_, clips, out, runner=None: (Path(out).parent.mkdir(parents=True,
                                                   exist_ok=True),
                             Path(out).write_bytes(b"x")))
    mad.delete_ad(p, "AD001", confirm=True)
    after = _hash_tree(p.root)
    assert before == after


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

    def _boom(*a, **k):
        raise AssertionError("零费用测试禁止真调付费链")
    monkeypatch.setattr(media, "run_image", _boom)
    monkeypatch.setattr(pd_video, "run_ciyuan_video", _boom)
    return TestClient(main.app)


def _login(client, name):
    r = client.post("/api/login", json={"username": name,
                                        "password": f"{name}-pass-1"})
    assert r.status_code == 200, r.text


def test_api_ads_isolation_and_gates(client, monkeypatch):
    from test_manju_assets import _api_project
    _login(client, "alice")
    _api_project(client, pid="manju_ad1")
    r = client.get("/api/projects/manju_ad1/manju/ads")
    assert r.status_code == 200, r.text
    assert r.json()["ads"] == [] and r.json()["empty_reason"]
    r = client.post("/api/projects/manju_ad1/manju/ads",
                    json={"name": "抹布广告", "product": "丝瓜抹布"})
    assert r.status_code == 201, r.text
    assert r.json()["ad"]["id"] == "AD001"
    # 付费文案生成无 confirm 闸门拦截（不调模型）
    r = client.post(
        "/api/projects/manju_ad1/manju/ads/AD001/copy/generate",
        json={"text_provider": "ark", "inspiration": "x"})
    assert r.status_code == 400 and "confirm" in r.text
    # 段生成旧模型/720P 拦截
    client.put("/api/projects/manju_ad1/manju/ads/AD001/copy",
               json={"text": COPY})
    client.put("/api/projects/manju_ad1/manju/ads/AD001/segments/doc",
               json={"text": AD_DOC})
    r = client.post(
        "/api/projects/manju_ad1/manju/ads/AD001/video/segments/1/generate",
        json={"model": "wan3", "confirm": True})
    assert r.status_code == 400, r.text
    r = client.post(
        "/api/projects/manju_ad1/manju/ads/AD001/video/segments/generate-all",
        json={"model": "seedance-2.5", "resolution": "720P",
              "confirm": True})
    assert r.status_code == 400, r.text
    r = client.get(
        "/api/projects/manju_ad1/manju/ads/AD001/video/segments")
    assert r.status_code == 200, r.text
    assert "广告" in r.json()["cost_scope"]
    # 删除无 confirm 拦截
    r = client.post("/api/projects/manju_ad1/manju/ads/AD001/delete",
                    json={"confirm": False})
    assert r.status_code == 400
    # 账号隔离
    client.post("/api/logout")
    _login(client, "bob")
    assert client.get(
        "/api/projects/manju_ad1/manju/ads").status_code == 404


def test_frontend_guards():
    from _adapter_src import adapter_source
    src = adapter_source()
    for token in ("sManjuAds", "剧内独立广告", "独立区，不占五步",
                  "/manju/ads", "产品原图", "绝不 AI 重绘",
                  "单独统计", "含广告成片", "scopeLabel",
                  "其中：广告", "其中：正剧"):
        assert token in src, token
    # 五步条不冒充第六步
    assert "MANJU_STEPS = ['原著来源', '改编剧本', '段提示词', '设定图', '逐段生成']" in src
