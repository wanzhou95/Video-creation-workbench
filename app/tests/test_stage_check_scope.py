"""阶段确认只校验本阶段文档 + 错误横幅摘要化回归。"""
from pathlib import Path

from app.checker import stage_relevant_errors
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parents[2]
ERRS = [
    "ERROR: SHOT-EP001-01: 出场设定指向不存在的《视觉设定.md》条目: 地点「二层 201 大床房（落地窗）」",
    "ERROR: SHOT-EP001-01: 缺少唯一且非空的首帧提示词",
    "ERROR: 剧本.md: EP001-SC001 缺少场次标题",
    "ERROR: 视觉设定.md: 人物「客人」缺少外观特征",
    "ERROR: MOTION-EP001-01: 时长与分镜不一致",
]


def test_write_confirm_not_blocked_by_old_storyboard():
    assert stage_relevant_errors("write", ERRS) == ["ERROR: 剧本.md: EP001-SC001 缺少场次标题"]


def test_assets_confirm_only_own_doc():
    assert stage_relevant_errors("assets", ERRS) == ["ERROR: 视觉设定.md: 人物「客人」缺少外观特征"]


def test_storyboard_keeps_shot_errors():
    got = stage_relevant_errors("storyboard", ERRS)
    assert any("SHOT-EP001-01" in e for e in got)
    assert not any("MOTION-" in e for e in got)


def test_nodes_confirm_uses_stage_scope():
    src = (ROOT / "app" / "app" / "node_queue.py").read_text(encoding="utf-8")
    assert "run_stage_check(stage" in src


def test_error_banner_summarized():
    html = (ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")
    assert "展开详情" in html and "items.slice(0, 3)" in html
    js = adapter_source()
    assert "展开详情" in js
