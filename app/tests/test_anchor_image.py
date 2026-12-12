"""生产页锚点出图按套件分流：Muse 建任务去重、原配置计费闸门、登记后缺图解除。tmp 项目 mock，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project

IMG_DOC = """# 图片提示词
## IMG-CHAR-01-QIXU-SHEET · 戚许三视图设定图
- 对应设定：人物「戚许」；登记槽位 REF-CHAR-01
### 可复制提示词
> 16:9 character sheet, glasses
## IMG-CHAR-01-QIXU-EXPRESSIONS · 戚许表情组
- 对应设定：人物「戚许」表情组；登记槽位 REF-CHAR-01
### 可复制提示词
> 16:9 expression sheet
## IMG-SCENE-01-RENTAL-ROOM · 出租屋场景锚点图
- 对应设定：地点「出租屋」；登记槽位 REF-SCENE-01
### 可复制提示词
> 16:9 empty rental room
"""
BOARD = """# 分镜
## SHOT-EP001-01 · 开场
- 时长：5
- 运镜：推镜
- 起点：桌前
- 动作：起身
- 终点：门口
- 台词：走
- 输入参考图：无（待补参考图：《戚许设定图》（用途：人物一致性，控制：面部标记，不得控制：姿态）、《出租屋锚点图》（用途：场景锚点，控制：动线，不得控制：人物位置））
### 首帧提示词
> man in room
"""


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "generation_suite": "muse",
         "format": {"aspect_ratio": "16:9"}}), encoding="utf-8")
    (root / "剧集" / "EP001" / "图片提示词.md").write_text(IMG_DOC, encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(BOARD, encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    return Project(root)


def test_muse_anchors_create_tasks_dedupe_and_slots(proj):
    st = nodes.anchor_status(proj, "EP001")
    # 三视图+4表情合并：EXPRESSIONS 并入 SHEET 主设定图，不再单独建任务
    assert st["suite"] == "muse" and st["aspect"] == "16:9" and len(st["anchors"]) == 2
    assert st["anchors"][0]["merged_labels"] == ["IMG-CHAR-01-QIXU-EXPRESSIONS"]
    out = nodes.create_anchor_image_tasks(proj, "EP001")
    assert len(out["created"]) == 2 and not out["failures"]
    targets = [c["target"] for c in out["created"]]
    assert len(set(targets)) == 2
    assert any("设定集/人物/戚许/身份" in t for t in targets)
    assert any("设定集/场景/出租屋" in t for t in targets)
    tasks = nodes.list_muse_tasks(proj, "EP001")
    assert all(t["kind"] == "image" for t in tasks)
    # 画幅按类别：人物主设定图 3:2 不跟视频 16:9，场景锚点跟视频画幅
    scene = next(t for t in tasks if t["node"]["id"].startswith("IMG-SCENE"))
    assert scene["params"]["aspect_ratio"] == "16:9" and "画幅 16:9" in scene["prompt"]
    sheet = next(t for t in tasks if t["node"]["id"].endswith("-SHEET"))
    assert "正面/侧面/背面三视图" in sheet["prompt"] and "4个表情" in sheet["prompt"]
    assert "喜/怒/哀/惊" in sheet["prompt"] and "同一服装" in sheet["prompt"]
    assert sheet["params"]["aspect_ratio"] == "3:2" and "画幅 3:2" in sheet["prompt"]
    assert "上排" in sheet["prompt"] and "下排" in sheet["prompt"]
    aspects = {a["label"]: a["aspect"] for a in st["anchors"]}
    assert aspects["IMG-CHAR-01-QIXU-SHEET"] == "3:2"
    assert aspects["IMG-SCENE-01-RENTAL-ROOM"] == "16:9"
    assert nodes.anchor_aspect({"category": "prop", "slot": ""}, "16:9") == "1:1"
    assert nodes.anchor_aspect({"category": "character", "slot": "closeup"}, "16:9") == "4:5"
    assert nodes.anchor_aspect({"category": "character", "slot": "expression"}, "16:9") == "1:1"
    again = nodes.create_anchor_image_tasks(proj, "EP001")
    assert not again["created"] and len(again["skipped"]) == 2  # 去重已建任务
    # 旧 EXPRESSIONS 标签映射到合并后的主设定图，不报未知、不重复出图
    alias = nodes.create_anchor_image_tasks(proj, "EP001", ["IMG-CHAR-01-QIXU-EXPRESSIONS"])
    assert not alias["created"] and alias["skipped"][0]["label"].endswith("-SHEET")


def test_registered_anchors_clear_missing_refs(proj):
    plan = media.parse_shots(proj.ep_dir("EP001"))[0]
    assert nodes.shot_reference_status(proj, plan)["missing"] == ["戚许设定图", "出租屋锚点图"]
    nodes.upload_asset(proj, b"png", "a.png", category="character", name="戚许", slot="turnaround")
    assert nodes.shot_reference_status(proj, plan)["missing"] == ["出租屋锚点图"]
    nodes.upload_asset(proj, b"png", "b.png", category="scene", name="出租屋")
    ref = nodes.shot_reference_status(proj, plan)
    assert ref["missing"] == [] and ref["ref_pending"] is False and len(ref["satisfied"]) == 2
    # 原配置视频组装也自动挂登记图（多参考），不再被待补标记拦
    job = media.build_video_job(proj, plan, ep="EP001", run_id="t", resolution="480P",
                                provider="wan3")
    assert job["parameters"]["mode"] == "reference_image" and len(job["references"]) == 2


def test_api_suite_requires_confirm_and_registers(proj, monkeypatch):
    nodes.set_project_suite(proj, "api")
    with pytest.raises(nodes.NodeError, match="confirm"):
        nodes.create_anchor_image_tasks(proj, "EP001", ["IMG-SCENE-01-RENTAL-ROOM"])
    calls = []
    def fake_run_image(prompt, **kw):
        calls.append(kw)
        out = kw["out_dir"] / "fake_v1.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"png")
        return {"status": "succeeded", "output_path": str(out), "version": 1}
    monkeypatch.setattr(media, "run_image", fake_run_image)
    out = nodes.create_anchor_image_tasks(
        proj, "EP001", ["IMG-SCENE-01-RENTAL-ROOM"], confirm=True)
    assert len(out["created"]) == 1 and calls[0]["aspect_ratio"] == "16:9"
    assert nodes.anchor_status(proj, "EP001")["anchors"][1]["registered"] is True


def test_frontend_anchor_copy_and_error_detail():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "一键建 Muse 出图任务（全部未登记）" in js
    assert "调 MiniMax image 出 9:16" not in js
    assert "produce/anchors" in js
    assert "三视图+4表情" in js  # 人物保存区主设定图槽位文案
    assert "object-fit:cover" not in js  # 预览完整显示不裁切
    assert js.count("object-fit:contain") >= 5
    assert "点击打开原图大图" in js  # 人物/队列/素材/锚点预览可点开
    assert "(j.error || '')" not in js  # 空错误已修


def test_material_reference_inference_preview_and_suspect(proj):
    # 旧锚点误出文件：素材库标注疑似错图，不删文件
    old = proj.ep_dir("EP001") / "制作成果" / "图片"
    old.mkdir(parents=True)
    (old / "IMG-CHAR-01-QIXU-SHEET_v2.jpeg").write_bytes(b"jpg")
    mats = nodes.list_materials(proj)
    suspect = next(m for m in mats if m["name"].endswith("SHEET_v2"))
    assert suspect["suspect"] is True and "疑似错图" in suspect["suspect_reason"]
    # 人物图引用推断为人物，绝不默认场景；预览不落盘
    pv = nodes.preview_material_reference(proj, source=proj, path=suspect["path"])
    assert pv["category"] == "character" and pv["slot"] == "turnaround"
    assert pv["ref_preview"].startswith("REF-CHAR-")
    assert "人物保存区" in pv["appears_in"]
    assert not nodes.list_assets(proj)
    ref = nodes.reference_material(proj, source=proj, path=suspect["path"], locked=True)
    assert ref["category"] == "character" and ref["locked"] is True
    assert ref["ref"].startswith("REF-CHAR-")
    # 场景/道具标签各自推断
    (old / "IMG-SCENE-01-X_v1.png").write_bytes(b"png")
    (old / "IMG-PROP-01-Y_v1.png").write_bytes(b"png")
    assert nodes.infer_material_reference(
        proj, "剧集/EP001/制作成果/图片/IMG-SCENE-01-X_v1.png")["category"] == "scene"
    assert nodes.infer_material_reference(
        proj, "剧集/EP001/制作成果/图片/IMG-PROP-01-Y_v1.png")["category"] == "prop"


def test_frontend_material_reference_confirm_dialog():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "引用到场景节点" not in js
    assert "引用登记确认" in js and "materials/reference/preview" in js
    assert "REF 编号预览" in js and "引用后出现于" in js
    assert "疑似错图待处理" in js


def test_anchor_regenerate_new_version_keeps_old_and_rollback(proj):
    # 先登记 v1（模拟已确认锚点图，文件名带 IMG 标签）
    v1 = proj.root / "设定集/人物/戚许/身份/IMG-CHAR-01-QIXU-SHEET_v1.png"
    v1.parent.mkdir(parents=True, exist_ok=True)
    v1.write_bytes(b"v1")
    nodes.register_asset(proj, category="character", name="戚许", file_path=v1,
                         version=1, slot="turnaround", source="muse")
    st = nodes.anchor_status(proj, "EP001")["anchors"][0]
    assert st["registered"] and st["asset_version"] == 1 and st["prompt"]
    # 一键全部只建未登记的（场景），已登记主设定图跳过
    out = nodes.create_anchor_image_tasks(proj, "EP001")
    assert [c["label"] for c in out["created"]] == ["IMG-SCENE-01-RENTAL-ROOM"]
    assert out["skipped"][0]["reason"] == "已登记"
    # 单张重新生成：建新版本任务，prompt 可编辑 + 修改意见，目标 v2 不覆盖 v1
    regen = nodes.create_anchor_image_tasks(
        proj, "EP001", ["IMG-CHAR-01-QIXU-SHEET"], regenerate=True,
        prompt_override="edited sheet prompt", note="去掉耳钉")
    assert len(regen["created"]) == 1 and regen["created"][0]["version"] == 2
    assert regen["created"][0]["target"].endswith("_v2.png")
    task = next(t for t in nodes.list_muse_tasks(proj, "EP001")
                if t["task_id"] == regen["created"][0]["task_id"])
    assert "edited sheet prompt" in task["prompt"] and "修改意见：去掉耳钉" in task["prompt"]
    assert task["params"]["regenerate"] is True and task["params"]["previous_version"] == 1
    # 进行中不重复建
    again = nodes.create_anchor_image_tasks(
        proj, "EP001", ["IMG-CHAR-01-QIXU-SHEET"], regenerate=True)
    assert not again["created"] and again["skipped"][0]["reason"] == "任务进行中"
    # 巡检回写后队列确认登记新版，旧版保留可回退
    target = proj.root / task["target"]["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"v2")
    nodes.muse_task_action(proj, "EP001", task["task_id"], "confirm")
    entry = next(a for a in nodes.list_assets(proj) if a["category"] == "character")
    assert entry["version"] == 2 and entry["path"].endswith("_v2.png")
    assert [v["version"] for v in entry["versions"]] == [1, 2]
    back = nodes.select_version(proj, entry["ref"], 1)
    assert back["version"] == 1 and back["locked"] is True
    assert (proj.root / back["path"]).read_bytes() == b"v1"
    assert (proj.root / entry["versions"][1]["path"]).read_bytes() == b"v2"  # 新版不删


def test_asset_regenerate_and_api_confirm_gate(proj, monkeypatch):
    entry = nodes.upload_asset(proj, b"v1", "a.png", category="scene", name="出租屋")
    r = nodes.regenerate_asset(proj, "EP001", entry["ref"], note="换干净浅灰背景")
    assert r["suite"] == "muse" and r["task"]["target"]["version"] >= 2
    assert "修改意见：换干净浅灰背景" in r["task"]["prompt"]
    with pytest.raises(nodes.NodeError, match="进行中"):
        nodes.regenerate_asset(proj, "EP001", entry["ref"])
    # 原配置套无 confirm 拒绝，confirm 后 mock 出新版登记（不真计费）
    nodes.muse_task_action(proj, "EP001", r["task"]["task_id"], "cancel")
    nodes.set_project_suite(proj, "api")
    with pytest.raises(nodes.NodeError, match="confirm"):
        nodes.regenerate_asset(proj, "EP001", entry["ref"])
    def fake_run_image(prompt, **kw):
        out = kw["out_dir"] / "fake_v9.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"png")
        return {"status": "succeeded", "output_path": str(out), "version": 9}
    monkeypatch.setattr(media, "run_image", fake_run_image)
    r2 = nodes.regenerate_asset(proj, "EP001", entry["ref"], confirm=True)
    assert r2["asset"]["version"] == 9 and len(r2["asset"]["versions"]) >= 2


def test_frontend_regenerate_entry_copy():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "一键建 Muse 出图任务（全部未登记）" in js
    assert "anchorRegenBtn" in js and "data-asset-regen" in js
    assert "重新生成锚点图" in js and "重新生成参考图" in js
    assert "旧图保留可回退" in js and "修改意见" in js
    assert "nodes/asset/regenerate" in js and "data-asset-version" in js
