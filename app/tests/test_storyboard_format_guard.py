"""分镜硬格式防复发：完整示例注入两套 + 自检 + 跨文档错误归下游。"""
from pathlib import Path

from app.checker import instruction_errors, stage_relevant_errors
from app.engine import _NO_CHECK_STAGES
from app.skills import STAGES, STORYBOARD_FORMAT_BLOCK

ROOT = Path(__file__).resolve().parents[2]
CROSS = [
    "ERROR: 分镜.md/视频提示词.md: SHOT 与 MOTION 未一一对应",
    "ERROR: SHOT-EP001-01: 分镜时长 9 秒与视频提示词 6 秒不一致；视频提示词时长必须与分镜一致",
    "ERROR: SHOT-EP001-01: 输入参考图必须使用完整 REF 语法",
    "ERROR: SHOT-EP001-01: 出场设定必须使用完整语法：《视觉设定.md》·<人物|造型|地点|道具>「<名称>」（控制：<范围>）",
    "ERROR: SHOT-EP001-01: 缺少唯一且非空的首帧提示词",
]


def test_storyboard_confirm_not_blocked_by_old_video_prompts():
    got = stage_relevant_errors("storyboard", CROSS)
    assert not any("MOTION" in e or "视频提示词" in e for e in got)
    assert len(got) == 3  # 只剩分镜自身格式错误


def test_video_prompts_owns_cross_doc_errors():
    got = stage_relevant_errors("video-prompts", CROSS)
    assert any("未一一对应" in e for e in got)
    assert any("时长 9 秒" in e for e in got)


def test_format_block_complete_example():
    for needle in ("REF-SCENE-01（顺序：1）· 输入/实景/",
                   "《视觉设定.md》·地点「",
                   "### 首帧提示词", "\n> <首帧提示词正文",
                   "ERROR=0 才可回写"):
        assert needle in STORYBOARD_FORMAT_BLOCK
    refs = STAGES["storyboard"].skill.refs
    assert "format-spec.md" in refs and "stage-contract.md" in refs


def test_both_suites_get_format_and_self_check():
    # 原配置套 system_prompt 与 Muse 套 skill_rules 共用 system_prompt()
    assert STORYBOARD_FORMAT_BLOCK in STAGES["storyboard"].skill.system_prompt()
    assert "storyboard" not in _NO_CHECK_STAGES  # 引擎生成后 run_check 自检修正
    nodes = (ROOT / "app" / "app" / "node_queue.py").read_text(encoding="utf-8")
    assert "写完后必须自检" in nodes and "不要把格式报错留给用户确认时" in nodes


def test_no_people_meta_lines_not_false_positive(tmp_path):
    ep = tmp_path / "EP001"; ep.mkdir()
    (ep / "分镜.md").write_text(
        "## SHOT-EP001-01 · 海边坡道\n"
        "- 出场设定：《视觉设定.md》·地点「海边坡道」（控制：坡道）；画外：人物「旁白」\n"
        "- 输入参考图：REF-SCENE-03（顺序：1）· 输入/实景/a.jpg《海边坡道》（用途：起始帧；控制：坡道；不得控制：人物）\n"
        "- 终点：不得添加杯具人物或额外家具。\n"
        "- 声音：[OS] 旁白：「海近了。」\n", encoding="utf-8")
    assert instruction_errors("storyboard", ep, "不要有人物") == []
