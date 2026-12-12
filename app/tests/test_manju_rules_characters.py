"""小说改漫剧规则同步 + 人物保存区。tmp 项目，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import checker, media, nodes
from app.project import Project
from app.skills import MANJU_STAGE_RULES, NODE_TEMPLATE_FRAGMENTS, STAGES


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "creator_authority": {"production_profile":
         {"choices": {"form": "二维动态漫"}}}}), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    return Project(root)


def test_manju_rules_injected_all_stages():
    for stage in ("novel-analyze", "develop", "write", "assets",
                  "storyboard", "image-prompts", "video-prompts"):
        prompt = STAGES[stage].skill.system_prompt()
        assert "小说改漫剧规则" in prompt and "检查清单" in prompt
    assert "后期叠加" in MANJU_STAGE_RULES["short-drama-storyboard"]
    sb = MANJU_STAGE_RULES["short-drama-storyboard"]
    assert "无（待补参考图：《戚许设定图》" in sb and "缺口之间只用、分隔" in sb
    assert "；画外：<人物|造型|地点|道具>「<名称>」" in sb and "不得再列画外" in sb
    assert "设定集/人物" in MANJU_STAGE_RULES["short-drama-assets"]
    for frag in ("system_overlay", "short_dialogue_fixed_voice", "asset_first",
                 "hook_ending", "one_action_shot"):
        assert frag in NODE_TEMPLATE_FRAGMENTS
    rules_file = Path(__file__).resolve().parent.parent / "rules" / "小说改漫剧分镜生成规则与复用模板.md"
    assert rules_file.exists() and "先锁资产" in rules_file.read_text(encoding="utf-8")


def test_checker_manju_warnings(proj):
    ep = proj.ep_dir("EP001")
    (ep / "视觉设定.md").write_text("## 人物 · 戚许\n", encoding="utf-8")
    (ep / "分镜.md").write_text(
        "## SHOT-EP001-01 · 选车\n- 时长：12s\n- 台词：" + "长" * 40 +
        "\n- 动作：系统面板弹出称号\n", encoding="utf-8")
    warns = checker._manju_rule_warnings(proj.root, ep)
    text = "\n".join(warns)
    assert "5-8s" in text and "短句化" in text and "后期叠加" in text
    assert "结尾钩子" in text and "人物保存区" in text
    assert all(w.startswith("WARN") for w in warns)


def test_character_save_slots_lock_and_auto_ref(proj):
    c = nodes.save_character(proj, "戚许", {"识别标记": "黑框眼镜+左手腕旧手表",
                                           "固定音色（B套）": "青年男声"})
    assert c["fields"]["识别标记"].startswith("黑框眼镜")
    assert (proj.root / "设定集" / "人物" / "戚许" / "人物.md").exists()
    e = nodes.upload_asset(proj, b"png", "a.png", category="character",
                           name="戚许", slot="turnaround")
    assert e["slot"] == "turnaround" and "人物/戚许/身份" in e["path"]
    e2 = nodes.upload_asset(proj, b"png", "b.png", category="character",
                            name="戚许", slot="expression")
    assert e2["ref"] != e["ref"]  # 不同槽位独立登记
    chars = nodes.list_characters(proj)
    assert chars[0]["slots"]["turnaround"][0]["ref"] == e["ref"]
    assert nodes.character_references(proj, prompt="戚许选三轮车") == []  # 未锁定不挂
    nodes.lock_asset(proj, e["ref"], True)
    refs = nodes.character_references(proj, prompt="戚许选三轮车")
    assert refs and refs[0]["path"] == e["path"] and refs[0]["role"] == "character"
    # Muse 生成任务自动挂锁定设定图（只建任务不计费）
    r = nodes.generate(proj, ep="EP001", suite="muse", kind="video",
                       mode="text_to_video", prompt="戚许点选蓝色三轮车")
    assert any(x["path"] == e["path"] for x in r["task"]["references"])
    # Muse 图片任务带槽位，确认回写后登记到人物保存区
    r2 = nodes.generate(proj, ep="EP001", suite="muse", kind="image",
                        mode="text_to_image", prompt="戚许特写", category="character",
                        name="戚许", slot="closeup")
    assert r2["task"]["asset"]["slot"] == "closeup"


def test_stage_task_manifest_carries_manju_rules(proj):
    r = nodes.create_stage_task(proj, ep="EP001", stage="storyboard")
    assert "后期叠加" in r["task"]["manju_rules"]
    assert "前4镜" in r["task"]["manju_checklist"]
    assert "小说改漫剧规则" in r["task"]["skill"]["rules"]
