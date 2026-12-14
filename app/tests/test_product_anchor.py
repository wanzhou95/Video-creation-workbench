"""商品包装锚点用上传原图覆盖：无需 AI 出图，视频参考直接挂载原图。

根因（2026-12-14 用户截图）：商品图在「商品图+卖点」步已上传到
输入/商品图/，但只作 product-analyze 分析输入，视觉设定卡片不显示、
图片锚点仍会 AI 重画包装、视频任务不挂载原图。带货包装必须用原图。
tmp+mock，不计费。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project

IMG_DOC = """# 图片提示词
## IMG-PROP-01 · 羽绒服清洁湿巾包装道具图
- 对应设定：道具「羽绒服清洁湿巾包装」；登记槽位 REF-PROP-01
### 可复制提示词
> product packaging
## IMG-PROP-02 · 清洁湿巾单片道具图
- 对应设定：道具「清洁湿巾单片」；登记槽位 REF-PROP-02
### 可复制提示词
> single wipe sheet
"""
BOARD = """# 分镜
## SHOT-EP001-01 · 亮包装
- 时长：5
- 起点：手持包装
- 动作：镜头推近包装
- 终点：包装特写
- 输入参考图：无（待补参考图：《羽绒服清洁湿巾包装》（用途：商品锚点，控制：包装版式，不得控制：人物））
### 首帧提示词
> hand holding package
"""


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "shortplay"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "输入" / "商品图").mkdir(parents=True)
    (root / "输入" / "商品图" / "P00_产品包装_原图.png").write_bytes(b"png")
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "商品短剧", "generation_suite": "muse",
         "format": {"aspect_ratio": "9:16"}}), encoding="utf-8")
    (root / "剧集" / "EP001" / "图片提示词.md").write_text(IMG_DOC, encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(BOARD, encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    return Project(root)


def test_packaging_anchor_covered_by_uploaded_product_image(proj):
    st = {a["label"]: a for a in nodes.anchor_status(proj, "EP001")["anchors"]}
    cov = st["IMG-PROP-01"]
    assert cov["covered"] is True and cov["covered_ref"] == "REF-PROD-01"
    assert cov["covered_path"] == "输入/商品图/P00_产品包装_原图.png"
    assert cov["covered_reason"] == "已有商品原图·无需出图"
    assert st["IMG-PROP-02"]["covered"] is False  # 单片内容物仍需出图
    out = nodes.create_anchor_image_tasks(proj, "EP001")
    assert {c["label"] for c in out["created"]} == {"IMG-PROP-02"}
    assert out["skipped"][0]["label"] == "IMG-PROP-01"
    assert out["skipped"][0]["reason"] == "已有商品原图·无需出图"


def test_shot_pending_packaging_anchor_satisfied_by_product_image(proj):
    plans = media.parse_shots(proj.ep_dir("EP001"))
    satisfied, missing = media.registered_anchor_refs(proj.root, plans[0])
    assert missing == []
    assert satisfied[0]["path"] == "输入/商品图/P00_产品包装_原图.png"
    assert satisfied[0]["ref"] == "REF-PROD-01"
    refs = nodes._shot_plan_references(proj, plans[0], {}, {})
    assert [r["path"] for r in refs] == ["输入/商品图/P00_产品包装_原图.png"]
