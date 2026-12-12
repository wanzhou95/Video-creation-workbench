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
    assert st["suite"] == "muse" and st["aspect"] == "16:9" and len(st["anchors"]) == 3
    out = nodes.create_anchor_image_tasks(proj, "EP001")
    assert len(out["created"]) == 3 and not out["failures"]
    targets = [c["target"] for c in out["created"]]
    assert len(set(targets)) == 3  # 三视图/表情不撞同一目标文件
    assert any("设定集/人物/戚许/身份" in t for t in targets)
    assert any("设定集/场景/出租屋" in t for t in targets)
    tasks = nodes.list_muse_tasks(proj, "EP001")
    assert all("16:9" in t["prompt"] and t["kind"] == "image" for t in tasks)
    again = nodes.create_anchor_image_tasks(proj, "EP001")
    assert not again["created"] and len(again["skipped"]) == 3  # 去重已建任务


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
    assert nodes.anchor_status(proj, "EP001")["anchors"][2]["registered"] is True


def test_frontend_anchor_copy_and_error_detail():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "一键建 Muse 出图任务（全部）" in js
    assert "调 MiniMax image 出 9:16" not in js
    assert "produce/anchors" in js
    assert "(j.error || '')" not in js  # 空错误已修
