"""商品短剧重构②：新阶段注册/简报注入/新旧流程链区分。"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import product_drama as pd
from app.skills import STAGES
from app.engine import _NO_CHECK_STAGES, _STAGE_TASKS
from app import nodes
from app.project import Project


def _proj(tmp_path, flow=None):
    root = tmp_path / "proj"
    root.mkdir(parents=True)
    cfg = {"title": "t", "creator_authority": {"production_profile":
           {"choices": {"form": "商品短剧"}}}}
    if flow:
        cfg["product_drama"] = {"flow": flow, "target_seconds": 600,
                                "target_model": "seedance",
                                "product": {"name": "测试产品",
                                            "selling_points": "卖点甲",
                                            "price": "9.9"},
                                "instruction": "男主改名阿强"}
    (root / "short-drama.json").write_text(json.dumps(cfg, ensure_ascii=False),
                                          encoding="utf-8")
    return Project(root)


def test_new_stages_registered():
    for stage, target in [("script-source", "原剧本.md"),
                          ("product-implant", "剧本.md"),
                          ("segment-prompts", "视频提示词.md")]:
        assert STAGES[stage].target == target
        assert stage in _NO_CHECK_STAGES
        assert stage in _STAGE_TASKS
        assert STAGES[stage].skill.dir.joinpath("SKILL.md").exists()


def test_chain_new_vs_legacy(tmp_path):
    assert nodes._stage_chain(_proj(tmp_path / "a", "drama10")) == \
        ("script-source", "product-implant", "segment-prompts")
    legacy = nodes._stage_chain(_proj(tmp_path / "b"))
    assert legacy[0] == "product-analyze" and "script-source" not in legacy


def test_brief_injection(tmp_path):
    p = _proj(tmp_path, "drama10")
    brief = nodes._product_drama_brief(p, "segment-prompts")
    assert "Seedance" in brief and "图片1" in brief and "测试产品" in brief
    implant = nodes._product_drama_brief(p, "product-implant")
    assert "男主改名阿强" in implant and "最高优先级" in implant
    assert nodes._product_drama_brief(p, "write") == ""
    assert pd.product_brief({}, "write") == ""


def test_settings_roundtrip(tmp_path):
    p = _proj(tmp_path, "drama10")
    out = p.set_product_drama({"target_seconds": 480})
    assert out["target_seconds"] == 480 and out["flow"] == "drama10"
    assert p.product_drama()["product"]["name"] == "测试产品"
