"""②产物③可识别格式回归（2026-12-18 用户要求）。

根因：②曾写成 SC 镜头稿（【SC001-1|4s|…】、无场景/人物行、
人物表不全），③段解析认不出、4s 低于段下限，靠临场合并丢结构。
修复：①②简报注入 SCRIPT_FORMAT_RULE + 生成后结构校验打回。
"""
from app import pd_script
from app.engine import _STAGE_TASKS

GOOD = (
    "# 《测试剧》\n\n## 人物表\n\n"
    "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n|---|---|---|---|---|\n"
    "| 小满 | 30 | 店主 | 米白大衣，低马尾 | 坚定；主角 |\n\n"
    "### 第一幕 雪街（0:00–1:10）\n"
    "#### 第1场｜雪街落机 0:00–1:10\n"
    "**场景**｜外景·老街·雪天清晨\n**人物**｜小满\n"
    "△【SC001-1｜4s｜全景】雪落老街（③与相邻镜头合并成段）。\n"
    "**小满**：（抬头）就是这里。\n"
)


def test_good_script_passes():
    assert pd_script.script_structure_errors(GOOD, 70) == []


def test_sc_shot_script_without_structure_rejected():
    bad = "### 第一幕（0:00–2:50）\n△【SC001-1|4s|全景】雪街。\n"
    errs = pd_script.script_structure_errors(bad, 170)
    assert errs and "③可识别格式" in errs[0]


def test_missing_scene_people_and_table_flagged():
    text = "#### 第1场｜老街 0:00–1:10\n正文。\n"
    errs = pd_script.script_structure_errors(text, 70)
    assert any("场景" in e and "人物" in e for e in errs)
    assert any("五列人物表" in e for e in errs)


def test_duration_shortfall_flagged():
    errs = pd_script.script_structure_errors(GOOD, 600)
    assert any("覆盖不足" in e for e in errs)


def test_brief_and_task_inject_format_rule():
    for stage in ("script-source", "product-implant"):
        brief = pd_script.product_brief({"target_seconds": 600}, stage)
        assert "③可识别格式" in brief and "5–28s" in brief
        assert "第1场" in brief and "场景" in brief
    assert "③可识别格式" in _STAGE_TASKS["product-implant"]
    assert "合并成5–28s段" in _STAGE_TASKS["product-implant"]
